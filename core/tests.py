from types import SimpleNamespace

from datetime import timedelta

from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Announcement, Feedback, House, Family, RT, RW, Resident, SecurityPersonnel, SecuritySchedule, User
from .views import get_internal_rw


class RTOnlyModeTests(SimpleTestCase):
    def test_rt_uses_retained_internal_rw(self):
        internal_rw = object()
        user = SimpleNamespace(
            role='rt',
            rt_profile=SimpleNamespace(rw=internal_rw),
        )

        self.assertIs(get_internal_rw(user), internal_rw)


class DashboardEndpointTests(TestCase):
    def setUp(self):
        rw_user = User.objects.create(email='rw@example.test', role='rw')
        self.rw = RW.objects.create(name='Wilayah', user=rw_user)
        self.user = User.objects.create(email='rt@example.test', role='rt', name='RT')
        self.rt = RT.objects.create(name='RT', user=self.user, rw=self.rw)
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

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
