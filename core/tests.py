from types import SimpleNamespace

from datetime import timedelta

from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Announcement, RT, RW, Resident, SecurityPersonnel, SecuritySchedule, User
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
