from types import SimpleNamespace

from datetime import timedelta
import base64
from decimal import Decimal
from uuid import uuid4

from django.test import SimpleTestCase, TestCase
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Announcement, CashAccount, CashTransaction, Feedback, FeeInvoice, FeeType, House, Family, RT, RW, Resident, ResidentRegistrationRequest, SecurityPersonnel, SecuritySchedule, User
from .views import get_internal_rw


class RTOnlyModeTests(SimpleTestCase):
    def test_rt_uses_retained_internal_rw(self):
        internal_rw = object()
        user = SimpleNamespace(
            role='rt',
            rt_profile=SimpleNamespace(rw=internal_rw),
        )

        self.assertIs(get_internal_rw(user), internal_rw)


class PublicRegistrationTests(TestCase):
    def test_registration_stores_required_profile_and_documents(self):
        rw_user = User.objects.create(email='rw-registration@example.test', role='rw')
        rw = RW.objects.create(name='Wilayah', user=rw_user)
        chair = User.objects.create(email='rt-registration@example.test', role='rt')
        rt = RT.objects.create(name='RT 08', user=chair, rw=rw)
        photo = 'data:image/png;base64,' + base64.b64encode(b'photo').decode()
        response = APIClient().post(f'/api/public/rt/{rt.id}/register/', {
            'name': 'Dina', 'email': 'dina-registration@example.test', 'phone': '0812', 'birth_place': 'Batam', 'birth_date': '2000-01-01', 'occupation': 'Karyawan', 'marital_status': 'istri', 'religion': 'islam', 'gender': 'female', 'block_number': 'A-08', 'kk': '3201010101010001', 'ktp': '3201010101010002', 'house_status': 'owner', 'password': 'Testpass123!', 'kk_photo': photo, 'ktp_photo': photo,
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        request = ResidentRegistrationRequest.objects.get(email='dina-registration@example.test')
        self.assertEqual(request.address, 'Perumahan Villa Muka Kuning RT 08, Blok A-08')
        self.assertEqual(request.kk_photo, b'photo')


class DashboardEndpointTests(TestCase):
    def setUp(self):
        rw_user = User.objects.create(email='rw@example.test', role='rw')
        self.rw = RW.objects.create(name='Wilayah', user=rw_user)
        self.user = User.objects.create(email='rt@example.test', role='rt', name='RT')
        self.rt = RT.objects.create(name='RT', user=self.user, rw=self.rw)
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_profile_without_login_and_later_account(self):
        response = self.client.post('/api/residents/', {'name': 'Anak'}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        resident = Resident.objects.get(pk=response.data['id'])
        self.assertIsNone(resident.user)
        self.assertEqual(resident.email, '')
        response = self.client.post(f'/api/residents/{resident.id}/create_login/', {'email': 'Anak@Example.test'}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        resident.refresh_from_db()
        self.assertEqual(resident.user.email, 'anak@example.test')
        self.assertTrue(resident.user.check_password(response.data['password']))
        self.assertEqual(self.client.post(f'/api/residents/{resident.id}/create_login/', {'email': 'other@example.test'}, format='json').status_code, 409)
        inactive = Resident.objects.create(name='Tidak aktif', rt=self.rt, status='tidak aktif')
        response = self.client.post(f'/api/residents/{inactive.id}/create_login/', {'email': 'inactive@example.test'}, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertFalse(response.data['active'])
        inactive.refresh_from_db()
        self.assertFalse(inactive.user.is_active)
        other = User.objects.create(email='other-rt@example.test', role='rt')
        RT.objects.create(name='RT lain', user=other, rw=self.rw)
        self.client.force_authenticate(user=other)
        self.assertEqual(self.client.post(f'/api/residents/{inactive.id}/create_login/', {'email': 'x@example.test'}, format='json').status_code, 404)
        self.client.force_authenticate(user=resident.user)
        self.assertEqual(self.client.post('/api/residents/', {'name': 'Dilarang'}, format='json').status_code, 403)

    def test_dashboard_endpoints_use_scoped_data_and_today(self):
        Announcement.objects.create(rt=self.rt, user=self.user, author='RT', title='Kabar', content='Info')
        other_user = User.objects.create(email='other@example.test', role='rt')
        other_rt = RT.objects.create(name='RT lain', user=other_user, rw=self.rw)
        Announcement.objects.create(rt=other_rt, user=other_user, author='RT lain', title='Lain', content='Info')
        today = timezone.localdate()
        for name, schedule_type, values in [
            ('Hari ini', 'daily', {'date': today}),
            ('Rentang aktif', 'weekly', {'start_date': today, 'end_date': today}),
            ('Besok', 'daily', {'date': today + timedelta(days=1)}),
        ]:
            SecuritySchedule.objects.create(rw=self.rw, name=name, shift='Pagi', time='08:00', schedule_type=schedule_type, **values)

        announcements = self.client.get('/api/announcements/latest/?limit=4')
        schedules = self.client.get('/api/security-schedules/today/')
        self.assertEqual(announcements.status_code, 200)
        self.assertEqual([item['title'] for item in announcements.data['results']], ['Kabar'])
        self.assertEqual(schedules.status_code, 200)
        self.assertCountEqual([item['name'] for item in schedules.data['results']], ['Hari ini', 'Rentang aktif'])

    def test_import_skips_duplicates_and_checks_permissions(self):
        rows = [
            {'name': 'Sari', 'email': 'sari@example.test', 'phone': '081234', 'address': 'Blok A', 'ktp': '3201010101010001'},
            {'name': 'Sari', 'email': 'SARI@example.test', 'phone': '081234', 'address': 'Blok A'},
            {'name': 'Invalid', 'email': 'invalid@example.test', 'phone': '081234', 'address': 'Blok B', 'ktp': '123'},
        ]
        response = self.client.post('/api/imports/residents/', {'rows': rows}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.data['created'], response.data['skipped'], len(response.data['errors'])), (1, 1, 1))
        resident = Resident.objects.get(email='sari@example.test')
        self.assertEqual(resident.rt, self.rt)
        self.assertIsNone(resident.user)

        personnel = {'name': 'Joko', 'phone': '081299'}
        response = self.client.post('/api/imports/security-personnel/', {'rows': [personnel, personnel]}, format='json')
        self.assertEqual((response.data['created'], response.data['skipped']), (1, 1))
        self.assertEqual(SecurityPersonnel.objects.get(name='Joko').rw, self.rw)

        warga = User.objects.create(email='warga@example.test', role='warga')
        self.client.force_authenticate(user=warga)
        self.assertEqual(self.client.post('/api/imports/residents/', {'rows': rows}, format='json').status_code, 403)

    def test_houses_families_scope_and_delete_protection(self):
        house_response = self.client.post('/api/houses/', {'number': 'A-01'}, format='json')
        self.assertEqual(house_response.status_code, 201)
        house_id = house_response.data['id']
        for index in (1, 2):
            response = self.client.post('/api/families/', {'house': house_id, 'number': f'320101010101000{index}', 'head_name': f'Keluarga {index}', 'occupancy': 'tenant'}, format='json')
            self.assertEqual(response.status_code, 201)
        self.assertEqual(self.client.delete(f'/api/houses/{house_id}/').status_code, 409)

        other_user = User.objects.create(email='rt2@example.test', role='rt')
        RT.objects.create(name='RT lain', user=other_user, rw=self.rw)
        self.client.force_authenticate(user=other_user)
        self.assertEqual(self.client.get(f'/api/houses/{house_id}/').status_code, 404)
        self.assertEqual(self.client.post('/api/families/', {'house': house_id, 'number': '3201010101010003', 'head_name': 'Lain'}, format='json').status_code, 400)
        other_house = House.objects.create(rt=other_user.rt_profile, number='B-01')
        other_family = Family.objects.create(rt=other_user.rt_profile, house=other_house, number='3201010101010004', head_name='Lain')
        self.client.force_authenticate(user=self.user)
        family = Family.objects.filter(house_id=house_id).first()
        resident = Resident.objects.create(name='A', email='a@example.test', phone='1', address='A', rt=self.rt, family=family)
        self.assertEqual(self.client.delete(f'/api/families/{family.id}/').status_code, 409)
        self.assertEqual(self.client.patch(f'/api/residents/{resident.id}/', {'family': other_family.id}, format='json').status_code, 400)
        self.assertEqual(self.client.patch(f'/api/residents/{resident.id}/', {'rt': other_user.rt_profile.id}, format='json').status_code, 200)
        resident.refresh_from_db()
        self.assertEqual(resident.rt, self.rt)
        self.assertEqual(self.client.patch(f'/api/residents/{resident.id}/', {'family': None}, format='json').status_code, 200)

    def test_resident_cannot_manage_other_users_or_feedback(self):
        warga = User.objects.create(email='warga2@example.test', role='warga', name='Warga')
        Resident.objects.create(name='Warga', email=warga.email, phone='1', address='A', rt=self.rt, user=warga)
        feedback = Feedback.objects.create(rt=self.rt, user=self.user, author='RT', title='Masukan', content='Pesan')
        self.client.force_authenticate(user=warga)
        self.assertEqual(self.client.patch(f'/api/users/{self.user.id}/', {'role': 'warga'}, format='json').status_code, 405)
        self.assertEqual(self.client.get(f'/api/users/{self.user.id}/').status_code, 404)
        self.assertEqual(self.client.post(f'/api/feedbacks/{feedback.id}/reply/', {'reply': 'A', 'replied_by': 'RT'}, format='json').status_code, 403)
        self.assertEqual(self.client.delete(f'/api/feedbacks/{feedback.id}/').status_code, 403)

    def test_new_and_reset_passwords_are_unique(self):
        passwords = []
        resident_id = None
        for index in (1, 2):
            response = self.client.post('/api/rt/create_resident/', {'name': f'Warga {index}', 'email': f'new{index}@example.test'}, format='json')
            self.assertEqual(response.status_code, 201)
            passwords.append(response.data['data']['generated_password'])
            resident_id = response.data['data']['resident_id']
            self.assertTrue(User.objects.get(email=f'new{index}@example.test').check_password(passwords[-1]))
        response = self.client.post(f'/api/rt/{resident_id}/reset_password/', {}, format='json')
        self.assertEqual(response.status_code, 200)
        passwords.append(response.data['data']['new_password'])
        self.assertEqual(len(set(passwords)), 3)

    def test_house_billing_partial_transfer_verification_and_idempotency(self):
        house = House.objects.create(rt=self.rt, number='A-01')
        fee = self.client.post('/api/fee-types/', {'name': 'Kebersihan', 'amount': '100000.00'}, format='json')
        self.assertEqual(fee.status_code, 201)
        generate_url = f"/api/fee-types/{fee.data['id']}/generate/"
        self.assertEqual(self.client.post(generate_url, {'period': '2026-12-01'}, format='json').data['created'], 1)
        self.assertEqual(self.client.post(generate_url, {'period': '2026-12-01'}, format='json').data['created'], 0)
        invoice = self.client.get('/api/fee-invoices/').data['results'][0]
        payload = {'idempotency_key': str(uuid4()), 'house': house.id, 'method': 'transfer', 'allocations': [{'invoice': invoice['id'], 'amount': '40000.00'}]}
        payment = self.client.post('/api/fee-payments/', payload, format='json')
        self.assertEqual(payment.status_code, 201)
        self.assertEqual(payment.data['status'], 'pending')
        receipt = self.client.get(f"/api/fee-payments/{payment.data['id']}/")
        self.assertEqual(receipt.status_code, 200)
        self.assertEqual(receipt.data['allocations'][0]['fee_name'], 'Kebersihan')
        self.assertEqual(self.client.get('/api/fee-invoices/').data['results'][0]['outstanding'], '100000.00')
        replay = self.client.post('/api/fee-payments/', payload, format='json')
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.data['id'], payment.data['id'])
        self.assertEqual(self.client.post(f"/api/fee-payments/{payment.data['id']}/verify/", {'decision': 'confirm'}, format='json').status_code, 200)
        self.assertEqual(self.client.get('/api/fee-invoices/').data['results'][0]['outstanding'], '60000.00')
        self.assertEqual(self.client.post(f"/api/fee-payments/{payment.data['id']}/verify/", {'decision': 'confirm'}, format='json').status_code, 409)
        overpay = {**payload, 'idempotency_key': str(uuid4()), 'method': 'cash', 'allocations': [{'invoice': invoice['id'], 'amount': '60000.01'}]}
        self.assertEqual(self.client.post('/api/fee-payments/', overpay, format='json').status_code, 400)

        other_user = User.objects.create(email='rt3@example.test', role='rt')
        RT.objects.create(name='RT 3', user=other_user, rw=self.rw)
        self.client.force_authenticate(user=other_user)
        self.assertEqual(self.client.get('/api/fee-invoices/').data['count'], 0)
        self.assertEqual(self.client.get(f"/api/fee-payments/{payment.data['id']}/").status_code, 404)
        self.assertEqual(self.client.post('/api/fee-payments/', {**payload, 'idempotency_key': str(uuid4())}, format='json').status_code, 404)

    def test_warga_transfer_is_scoped_and_conflicting_verification_fails(self):
        house = House.objects.create(rt=self.rt, number='A-02')
        family = Family.objects.create(rt=self.rt, house=house, number='3201010101010005', head_name='Warga')
        warga = User.objects.create(email='pay@example.test', role='warga', name='Warga')
        Resident.objects.create(rt=self.rt, user=warga, family=family, name='Warga', email=warga.email, phone='1', address='A')
        fee = self.client.post('/api/fee-types/', {'name': 'Iuran', 'amount': '100.00'}, format='json')
        fee_id = fee.data['id']
        self.client.post(f'/api/fee-types/{fee_id}/generate/', {'period': '2026-12-01'}, format='json')
        invoice_id = self.client.get('/api/fee-invoices/').data['results'][0]['id']
        self.client.force_authenticate(user=warga)
        payload = {'idempotency_key': str(uuid4()), 'house': house.id, 'method': 'transfer', 'allocations': [{'invoice': invoice_id, 'amount': '100.00'}]}
        first = self.client.post('/api/fee-payments/', payload, format='json')
        second = self.client.post('/api/fee-payments/', {**payload, 'idempotency_key': str(uuid4())}, format='json')
        self.assertEqual((first.status_code, second.status_code), (201, 201))
        self.assertEqual(self.client.post(f"/api/fee-payments/{first.data['id']}/verify/", {'decision': 'confirm'}, format='json').status_code, 403)
        self.assertEqual(self.client.post('/api/fee-payments/', {**payload, 'idempotency_key': str(uuid4()), 'method': 'cash'}, format='json').status_code, 403)
        self.client.force_authenticate(user=self.user)
        self.assertEqual(self.client.post(f"/api/fee-payments/{first.data['id']}/verify/", {'decision': 'confirm'}, format='json').status_code, 200)
        self.assertEqual(self.client.post(f"/api/fee-payments/{second.data['id']}/verify/", {'decision': 'confirm'}, format='json').status_code, 409)
        self.assertEqual(self.client.get('/api/fee-invoices/').data['results'][0]['outstanding'], '0.00')
        self.assertEqual(self.client.post(f"/api/fee-payments/{first.data['id']}/reverse/", {'reason': 'Salah catat'}, format='json').status_code, 200)
        self.assertEqual(self.client.get('/api/fee-invoices/').data['results'][0]['outstanding'], '100.00')
        self.assertEqual(self.client.post(f"/api/fee-payments/{first.data['id']}/reverse/", {'reason': 'Salah catat'}, format='json').status_code, 409)

    def test_scheduled_generation_is_idempotent(self):
        House.objects.create(rt=self.rt, number='A-03')
        FeeType.objects.create(rt=self.rt, name='Bulanan', amount='15000.00')
        call_command('generate_monthly_fees', period='2026-12-01', verbosity=0)
        call_command('generate_monthly_fees', period='2026-12-01', verbosity=0)
        self.assertEqual(FeeInvoice.objects.count(), 1)

    def test_password_change_revokes_access_and_refresh_tokens(self):
        self.user.set_password('SandiLama!892')
        self.user.save()
        client = APIClient()
        login = client.post('/api/auth/login/', {'email': self.user.email, 'password': 'SandiLama!892'}, format='json')
        self.assertEqual(login.status_code, 200)
        access, refresh = login.data['access'], login.data['refresh']
        client.credentials(HTTP_AUTHORIZATION=f'Bearer {access}')
        self.assertEqual(client.post('/api/auth/change-password/', {'old_password': 'salah', 'new_password': 'SandiBaru!583'}, format='json').status_code, 400)
        self.assertEqual(client.post('/api/auth/change-password/', {'old_password': 'SandiLama!892', 'new_password': 'SandiBaru!583'}, format='json').status_code, 200)
        self.assertEqual(client.get('/api/residents/').status_code, 401)
        client.credentials()
        self.assertEqual(client.post('/api/auth/refresh/', {'refresh': refresh}, format='json').status_code, 401)
        self.assertEqual(client.post('/api/auth/login/', {'email': self.user.email, 'password': 'SandiBaru!583'}, format='json').status_code, 200)

    def test_cash_requires_chair_approval_and_preserves_balance_history(self):
        staff_response = self.client.post('/api/rt-staff/', {'name': 'Bendahara', 'email': 'bendahara@example.test'}, format='json')
        self.assertEqual(staff_response.status_code, 201)
        login_client = APIClient()
        login = login_client.post('/api/auth/login/', {'email': 'bendahara@example.test', 'password': staff_response.data['password']}, format='json')
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.data['user']['role'], 'staff')
        login_client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")
        self.assertEqual(login_client.get('/api/cash-accounts/').status_code, 200)
        self.assertEqual(login_client.get('/api/rt-staff/').status_code, 403)
        self.assertEqual(login_client.get('/api/fee-types/').status_code, 200)
        self.assertEqual(login_client.post('/api/fee-types/', {'name': 'Kebersihan', 'amount': '1000.00'}, format='json').status_code, 201)
        staff = User.objects.get(email='bendahara@example.test')
        account = self.client.post('/api/cash-accounts/', {'name': 'Kas Tunai', 'kind': 'cash', 'opening_balance': '100.00'}, format='json')
        self.assertEqual(account.status_code, 201)
        self.client.force_authenticate(user=staff)
        payload = {'account': account.data['id'], 'idempotency_key': str(uuid4()), 'direction': 'out', 'amount': '60.00', 'description': 'Kebersihan', 'transaction_date': '2026-12-01'}
        expense = self.client.post('/api/cash-transactions/', payload, format='json')
        self.assertEqual(expense.status_code, 201)
        self.assertEqual(expense.data['status'], 'pending')
        self.assertEqual(self.client.post('/api/cash-transactions/', payload, format='json').data['id'], expense.data['id'])
        self.assertEqual(self.client.post(f"/api/cash-transactions/{expense.data['id']}/decide/", {'decision': 'approve'}, format='json').status_code, 403)
        self.assertEqual(self.client.get('/api/cash-accounts/').data['results'][0]['balance'], '100.00')
        self.client.force_authenticate(user=self.user)
        self.assertEqual(self.client.post(f"/api/cash-transactions/{expense.data['id']}/decide/", {'decision': 'approve'}, format='json').status_code, 200)
        self.assertEqual(self.client.get('/api/cash-accounts/').data['results'][0]['balance'], '40.00')
        self.assertEqual(self.client.post(f"/api/cash-transactions/{expense.data['id']}/decide/", {'decision': 'approve'}, format='json').status_code, 409)
        self.assertEqual(self.client.post(f"/api/cash-transactions/{expense.data['id']}/reverse/", {'reason': 'Salah catat'}, format='json').status_code, 200)
        self.assertEqual(self.client.get('/api/cash-accounts/').data['results'][0]['balance'], '100.00')
        self.assertEqual(self.client.get('/api/cash-transactions/').data['results'][0]['status'], 'reversed')
        self.assertEqual(self.client.post(f"/api/rt-staff/{staff_response.data['staff']['id']}/set_active/", {'active': False}, format='json').status_code, 200)
        self.assertEqual(login_client.get('/api/cash-accounts/').status_code, 401)

    def test_cash_cannot_approve_more_than_balance(self):
        account = self.client.post('/api/cash-accounts/', {'name': 'Bank', 'kind': 'bank', 'opening_balance': '10.00'}, format='json')
        expense = self.client.post('/api/cash-transactions/', {'account': account.data['id'], 'idempotency_key': str(uuid4()), 'direction': 'out', 'amount': '11.00', 'description': 'Perbaikan', 'transaction_date': '2026-12-01'}, format='json')
        self.assertEqual(self.client.post(f"/api/cash-transactions/{expense.data['id']}/decide/", {'decision': 'approve'}, format='json').status_code, 400)
        self.assertEqual(self.client.get('/api/cash-accounts/').data['results'][0]['balance'], '10.00')

    def test_letter_workflow_is_private_numbered_and_immutable_after_review(self):
        warga = User.objects.create(email='letter@example.test', role='warga', name='Warga')
        resident = Resident.objects.create(rt=self.rt, user=warga, name='Nama Awal', email=warga.email, phone='1', address='Blok A', ktp='3201010101010001')
        self.client.force_authenticate(user=warga)
        payload = {'kind': 'domicile', 'purpose': 'Keperluan administrasi', 'status': 'approved', 'number': 'PALSU'}
        first = self.client.post('/api/letter-requests/', payload, format='json')
        second = self.client.post('/api/letter-requests/', payload, format='json')
        self.assertEqual((first.status_code, second.status_code), (201, 201))
        self.assertEqual(first.data['status'], 'pending')
        self.assertEqual(first.data['number'], '')
        self.assertEqual(self.client.post(f"/api/letter-requests/{first.data['id']}/decide/", {'decision': 'approve'}, format='json').status_code, 403)
        self.client.force_authenticate(user=self.user)
        approved = self.client.post(f"/api/letter-requests/{first.data['id']}/decide/", {'decision': 'approve'}, format='json')
        approved2 = self.client.post(f"/api/letter-requests/{second.data['id']}/decide/", {'decision': 'approve'}, format='json')
        self.assertEqual((approved.status_code, approved2.status_code), (200, 200))
        self.assertNotEqual(approved.data['number'], approved2.data['number'])
        self.assertEqual(self.client.post(f"/api/letter-requests/{first.data['id']}/decide/", {'decision': 'approve'}, format='json').status_code, 409)
        resident.name = 'Nama Berubah'
        resident.save(update_fields=['name'])
        self.assertEqual(self.client.get(f"/api/letter-requests/{first.data['id']}/").data['applicant_name'], 'Nama Awal')
        other = User.objects.create(email='other-letter@example.test', role='warga')
        Resident.objects.create(rt=self.rt, user=other, name='Lain', email=other.email, phone='2', address='Blok B')
        self.client.force_authenticate(user=other)
        self.assertEqual(self.client.get(f"/api/letter-requests/{first.data['id']}/").status_code, 404)

    def test_secretary_and_collector_have_distinct_scoped_permissions(self):
        secretary_response = self.client.post('/api/rt-staff/', {'name': 'Sekretaris', 'email': 'sekretaris@example.test', 'position': 'sekretaris'}, format='json')
        collector_response = self.client.post('/api/rt-staff/', {'name': 'Penagih', 'email': 'penagih@example.test', 'position': 'penagih'}, format='json')
        self.assertEqual((secretary_response.status_code, collector_response.status_code), (201, 201))
        secretary = User.objects.get(email='sekretaris@example.test')
        collector = User.objects.get(email='penagih@example.test')
        user_client = APIClient()
        login = user_client.post('/api/auth/login/', {'email': secretary.email, 'password': secretary_response.data['password']}, format='json')
        self.assertEqual(login.data['user']['staff_position'], 'sekretaris')
        self.client.force_authenticate(user=secretary)
        house = self.client.post('/api/houses/', {'number': 'S-01'}, format='json')
        self.assertEqual(house.status_code, 201)
        family = self.client.post('/api/families/', {'house': house.data['id'], 'number': '3201010101010006', 'head_name': 'Sari'}, format='json')
        self.assertEqual(family.status_code, 201)
        self.assertEqual(self.client.post('/api/rt/create_resident/', {'name': 'Sari', 'email': 'sari2@example.test'}, format='json').status_code, 201)
        self.assertEqual(self.client.get('/api/letter-requests/').status_code, 200)
        self.assertEqual(self.client.get('/api/cash-accounts/').status_code, 403)
        self.assertEqual(self.client.post('/api/imports/security-personnel/', {'rows': [{'name': 'X', 'phone': '1'}]}, format='json').status_code, 403)
        self.client.force_authenticate(user=self.user)
        fee = self.client.post('/api/fee-types/', {'name': 'Sampah', 'amount': '1000.00'}, format='json')
        self.client.post(f"/api/fee-types/{fee.data['id']}/generate/", {'period': '2026-12-01'}, format='json')
        invoice = self.client.get('/api/fee-invoices/').data['results'][0]
        self.client.force_authenticate(user=collector)
        self.assertEqual(self.client.get('/api/houses/').status_code, 403)
        self.assertEqual(self.client.post('/api/fee-types/', {'name': 'Lain', 'amount': '1.00'}, format='json').status_code, 403)
        payload = {'idempotency_key': str(uuid4()), 'house': house.data['id'], 'method': 'transfer', 'allocations': [{'invoice': invoice['id'], 'amount': '500.00'}]}
        payment = self.client.post('/api/fee-payments/', payload, format='json')
        self.assertEqual(payment.status_code, 201)
        self.assertEqual(self.client.post(f"/api/fee-payments/{payment.data['id']}/verify/", {'decision': 'confirm'}, format='json').status_code, 403)
        self.assertEqual(self.client.get('/api/cash-accounts/').status_code, 403)

    def test_inventory_loan_stock_return_and_scoping(self):
        resident = Resident.objects.create(rt=self.rt, name='Warga', email='borrower@example.test', phone='1', address='A')
        asset = self.client.post('/api/assets/', {'name': 'Kursi', 'quantity': 3, 'condition': 'good'}, format='json')
        self.assertEqual(asset.status_code, 201)
        today = timezone.localdate().isoformat()
        payload = {'idempotency_key': str(uuid4()), 'asset': asset.data['id'], 'resident': resident.id, 'quantity': 2, 'borrowed_on': today}
        loan = self.client.post('/api/asset-loans/', payload, format='json')
        self.assertEqual(loan.status_code, 201)
        self.assertEqual(self.client.post('/api/asset-loans/', payload, format='json').data['id'], loan.data['id'])
        self.assertEqual(self.client.get('/api/assets/').data['results'][0]['available'], 1)
        self.assertEqual(self.client.post('/api/asset-loans/', {**payload, 'idempotency_key': str(uuid4())}, format='json').status_code, 400)
        self.assertEqual(self.client.patch(f"/api/assets/{asset.data['id']}/", {'quantity': 1}, format='json').status_code, 400)
        self.assertEqual(self.client.delete(f'/api/residents/{resident.id}/').status_code, 409)
        self.assertEqual(self.client.post(f"/api/asset-loans/{loan.data['id']}/return_item/", {'returned_on': today}, format='json').status_code, 200)
        self.assertEqual(self.client.post(f"/api/asset-loans/{loan.data['id']}/return_item/", {'returned_on': today}, format='json').status_code, 409)
        self.assertEqual(self.client.get('/api/assets/').data['results'][0]['available'], 3)
        self.assertEqual(self.client.post('/api/asset-maintenance/', {'asset': asset.data['id'], 'description': 'Diperbaiki', 'performed_on': today}, format='json').status_code, 201)
        other_user = User.objects.create(email='other-inventory@example.test', role='rt')
        RT.objects.create(name='RT lain', user=other_user, rw=self.rw)
        self.client.force_authenticate(user=other_user)
        self.assertEqual(self.client.get('/api/assets/').data['count'], 0)
        self.assertEqual(self.client.post('/api/asset-maintenance/', {'asset': asset.data['id'], 'description': 'Lain', 'performed_on': today}, format='json').status_code, 404)

    def test_event_visibility_and_cancellation_are_scoped(self):
        event = self.client.post('/api/community-events/', {'title': 'Kerja bakti', 'kind': 'work', 'scheduled_at': '2026-12-30T08:00:00+07:00', 'location': 'Pos RT', 'status': 'cancelled'}, format='json')
        self.assertEqual(event.status_code, 201)
        self.assertEqual(event.data['status'], 'scheduled')
        warga = User.objects.create(email='event@example.test', role='warga')
        Resident.objects.create(rt=self.rt, user=warga, name='Warga', email=warga.email, phone='1', address='A')
        self.client.force_authenticate(user=warga)
        self.assertEqual(self.client.get('/api/community-events/').data['count'], 1)
        self.assertEqual(self.client.post(f"/api/community-events/{event.data['id']}/cancel/", {'reason': 'Hujan'}, format='json').status_code, 403)
        self.client.force_authenticate(user=self.user)
        self.assertEqual(self.client.post(f"/api/community-events/{event.data['id']}/cancel/", {'reason': 'Hujan'}, format='json').status_code, 200)
        self.assertEqual(self.client.patch(f"/api/community-events/{event.data['id']}/", {'title': 'Diubah'}, format='json').status_code, 409)
        self.assertEqual(self.client.get('/api/community-events/').data['results'][0]['cancellation_reason'], 'Hujan')

    def test_dashboard_summary_counts_all_rows_and_excludes_pending_cash(self):
        for index in range(12):
            Resident.objects.create(rt=self.rt, name=f'Warga {index}', email=f'p{index}@example.test', phone='1', address='A')
        account = CashAccount.objects.create(rt=self.rt, name='Kas', kind='cash', opening_balance='100.00')
        CashTransaction.objects.create(rt=self.rt, account=account, idempotency_key=uuid4(), direction='in', amount='25.00', description='Masuk', transaction_date=timezone.localdate(), status='posted', created_by=self.user)
        CashTransaction.objects.create(rt=self.rt, account=account, idempotency_key=uuid4(), direction='out', amount='80.00', description='Menunggu', transaction_date=timezone.localdate(), status='pending', created_by=self.user)
        summary = self.client.get('/api/dashboard-summary/')
        self.assertEqual(summary.status_code, 200)
        self.assertEqual(summary.data['residents_total'], 12)
        self.assertEqual(summary.data['residents_active'], 12)
        self.assertEqual(Decimal(summary.data['cash_balance']), Decimal('125.00'))
        self.assertEqual(Decimal(summary.data['month_expense']), Decimal('0.00'))
        warga = User.objects.create(email='summary@example.test', role='warga')
        self.client.force_authenticate(user=warga)
        self.assertEqual(self.client.get('/api/dashboard-summary/').status_code, 403)

    def test_transaction_attachments_are_bounded_scoped_and_downloaded_safely(self):
        house = House.objects.create(rt=self.rt, number='L-01')
        family = Family.objects.create(rt=self.rt, house=house, number='3201010101010021', head_name='Pemohon')
        warga = User.objects.create(email='proof@example.test', role='warga')
        Resident.objects.create(rt=self.rt, user=warga, family=family, name='Pemohon', email=warga.email, phone='1', address='A')
        fee = self.client.post('/api/fee-types/', {'name': 'Bukti', 'amount': '100.00'}, format='json')
        self.client.post(f"/api/fee-types/{fee.data['id']}/generate/", {'period': '2026-12-01'}, format='json')
        invoice = self.client.get('/api/fee-invoices/').data['results'][0]
        self.client.force_authenticate(user=warga)
        payment = self.client.post('/api/fee-payments/', {'idempotency_key': str(uuid4()), 'house': house.id, 'method': 'transfer', 'allocations': [{'invoice': invoice['id'], 'amount': '10.00'}]}, format='json')
        url = f"/api/attachments/fee/{payment.data['id']}/"
        invalid = self.client.post(url, {'file': SimpleUploadedFile('palsu.pdf', b'not a pdf')}, format='multipart')
        self.assertEqual(invalid.status_code, 400)
        oversized = self.client.post(url, {'file': SimpleUploadedFile('besar.pdf', b'%PDF-' + b'x' * (1024 * 1024))}, format='multipart')
        self.assertEqual(oversized.status_code, 400)
        proof = b'%PDF-1.4\ncontoh'
        uploaded = self.client.post(url, {'file': SimpleUploadedFile('bukti.pdf', proof)}, format='multipart')
        self.assertEqual(uploaded.status_code, 201)
        response = self.client.get(f"{url}{uploaded.data['id']}/")
        self.assertEqual(response.content, proof)
        self.assertIn('attachment', response['Content-Disposition'])
        self.assertEqual(response['Cache-Control'], 'private, no-store')
        for index in (2, 3):
            self.assertEqual(self.client.post(url, {'file': SimpleUploadedFile(f'bukti{index}.pdf', proof)}, format='multipart').status_code, 201)
        self.assertEqual(self.client.post(url, {'file': SimpleUploadedFile('bukti4.pdf', proof)}, format='multipart').status_code, 400)
        other = User.objects.create(email='proof-other@example.test', role='warga')
        Resident.objects.create(rt=self.rt, user=other, family=family, name='Lain', email=other.email, phone='2', address='A')
        self.client.force_authenticate(user=other)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_authenticate(user=self.user)
        self.assertEqual(self.client.post(f"/api/fee-payments/{payment.data['id']}/verify/", {'decision': 'confirm'}, format='json').status_code, 200)
        self.assertEqual(self.client.post(url, {'file': SimpleUploadedFile('bukti.pdf', proof)}, format='multipart').status_code, 409)

    def test_cash_attachment_is_restricted_to_rt_finance_staff(self):
        account = self.client.post('/api/cash-accounts/', {'name': 'Lampiran kas', 'kind': 'cash', 'opening_balance': '0.00'}, format='json')
        entry = self.client.post('/api/cash-transactions/', {'account': account.data['id'], 'idempotency_key': str(uuid4()), 'direction': 'in', 'amount': '10.00', 'description': 'Pemasukan', 'transaction_date': '2026-12-01'}, format='json')
        url = f"/api/attachments/cash/{entry.data['id']}/"
        uploaded = self.client.post(url, {'file': SimpleUploadedFile('bukti.png', b'\x89PNG\r\n\x1a\ncontoh')}, format='multipart')
        self.assertEqual(uploaded.status_code, 201)
        other = User.objects.create(email='other-cash@example.test', role='rt')
        RT.objects.create(name='RT lain', user=other, rw=self.rw)
        self.client.force_authenticate(user=other)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_resident_exit_revokes_login_and_reentry_requires_chair_activation(self):
        user = User(email='move@example.test', role='warga', name='Warga')
        user.set_password('WargaLama!892')
        user.save()
        resident = Resident.objects.create(rt=self.rt, user=user, name='Warga', email=user.email, phone='1', address='A')
        user_client = APIClient()
        login = user_client.post('/api/auth/login/', {'email': user.email, 'password': 'WargaLama!892'}, format='json')
        token, refresh = login.data['access'], login.data['refresh']
        date = timezone.localdate().isoformat()
        payload = {'idempotency_key': str(uuid4()), 'resident': resident.id, 'kind': 'out', 'effective_on': date}
        leave = self.client.post('/api/resident-movements/', payload, format='json')
        self.assertEqual(leave.status_code, 201)
        self.assertEqual(self.client.post('/api/resident-movements/', payload, format='json').data['id'], leave.data['id'])
        resident.refresh_from_db(); user.refresh_from_db()
        self.assertEqual(resident.status, 'tidak aktif')
        self.assertFalse(user.is_active)
        user_client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')
        self.assertEqual(user_client.get('/api/residents/').status_code, 401)
        user_client.credentials()
        self.assertNotEqual(user_client.post('/api/auth/refresh/', {'refresh': refresh}, format='json').status_code, 200)
        self.assertEqual(self.client.post(f'/api/residents/{resident.id}/login_status/', {'active': True, 'reason': 'Aktif'}, format='json').status_code, 400)
        enter = self.client.post('/api/resident-movements/', {**payload, 'idempotency_key': str(uuid4()), 'kind': 'in'}, format='json')
        self.assertEqual(enter.status_code, 201)
        user.refresh_from_db(); resident.refresh_from_db()
        self.assertEqual(resident.status, 'aktif')
        self.assertFalse(user.is_active)
        self.assertEqual(self.client.post(f'/api/residents/{resident.id}/login_status/', {'active': True, 'reason': 'Warga kembali'}, format='json').status_code, 200)
        user.refresh_from_db(); self.assertTrue(user.is_active)
        self.assertEqual(self.client.post(f"/api/resident-movements/{leave.data['id']}/reverse/", {'reason': 'Salah'}, format='json').status_code, 409)
        self.assertEqual(self.client.post(f"/api/resident-movements/{enter.data['id']}/reverse/", {'reason': 'Salah'}, format='json').status_code, 200)
        user.refresh_from_db(); resident.refresh_from_db()
        self.assertEqual(resident.status, 'tidak aktif')
        self.assertFalse(user.is_active)

    def test_movement_correction_restores_unchanged_prior_login(self):
        user = User.objects.create(email='undo@example.test', role='warga', is_active=True)
        resident = Resident.objects.create(rt=self.rt, user=user, name='Warga', email=user.email, phone='1', address='A')
        event = self.client.post('/api/resident-movements/', {'idempotency_key': str(uuid4()), 'resident': resident.id, 'kind': 'death', 'effective_on': timezone.localdate().isoformat()}, format='json')
        self.assertEqual(event.status_code, 201)
        self.assertEqual(self.client.patch(f'/api/residents/{resident.id}/', {'status': 'aktif'}, format='json').status_code, 400)
        self.assertEqual(self.client.post(f"/api/resident-movements/{event.data['id']}/reverse/", {'reason': 'Data keliru'}, format='json').status_code, 200)
        user.refresh_from_db(); resident.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertEqual(resident.status, 'aktif')
        self.assertEqual(self.client.post(f"/api/resident-movements/{event.data['id']}/reverse/", {'reason': 'Ulang'}, format='json').status_code, 409)
