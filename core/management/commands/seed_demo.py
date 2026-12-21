from datetime import date

from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import Announcement, Feedback, RT, RW, Resident, SecurityPersonnel, SecuritySchedule, User


DEMO_PASSWORD = 'DemoRT123!'


def demo_user(email, name, role, active=True):
    user, _ = User.objects.get_or_create(email=email)
    user.name = name
    user.role = role
    user.is_active = active
    user.set_password(DEMO_PASSWORD)
    user.save()
    return user


class Command(BaseCommand):
    help = 'Create idempotent local demo data for RT-only mode.'

    @transaction.atomic
    def handle(self, *args, **options):
        rw_user = demo_user('internal-rw@rt.local', 'Pemilik Internal', 'rw', active=False)
        rw, _ = RW.objects.get_or_create(
            user=rw_user,
            defaults={'name': 'Wilayah Internal', 'area': 'RT 01'},
        )

        rt_user = demo_user('rt01@demo.local', 'Ketua RT 01', 'rt')
        rt, _ = RT.objects.update_or_create(
            user=rt_user,
            defaults={
                'name': 'RT 01',
                'rw': rw,
                'area': 'Perumahan Demo',
                'phone': '081234567890',
                'address': 'Jl. Melati Raya',
            },
        )

        resident_rows = [
            ('andi@demo.local', 'Andi Pratama', '081200000001', 'Blok A No. 01', '3201010101010001', 'Kurniawan'),
            ('siti@demo.local', 'Siti Rahma', '081200000002', 'Blok A No. 02', '3201010101010002', 'Siti Rahma'),
            ('budi@demo.local', 'Budi Santoso', '081200000003', 'Blok B No. 04', '3201010101010003', 'Budi Santoso'),
        ]
        residents = []
        for email, name, phone, address, ktp, head in resident_rows:
            user = demo_user(email, name, 'warga')
            resident, _ = Resident.objects.update_or_create(
                user=user,
                defaults={
                    'name': name,
                    'email': email,
                    'phone': phone,
                    'address': address,
                    'status': 'aktif',
                    'ktp': ktp,
                    'kk': ktp[:-1] + '9',
                    'jumlah_keluarga': 3,
                    'kepala_keluarga': head,
                    'rt': rt,
                },
            )
            residents.append((user, resident))

        personnel, _ = SecurityPersonnel.objects.update_or_create(
            rw=rw,
            name='Pak Joko',
            defaults={
                'phone': '081299999999',
                'email': 'joko@demo.local',
                'address': 'Pos Keamanan',
                'area': 'RT 01',
                'status': 'aktif',
                'notes': 'Petugas shift malam',
            },
        )
        SecuritySchedule.objects.update_or_create(
            rw=rw,
            name=personnel.name,
            shift='Malam',
            date=date.today(),
            defaults={
                'user': rt_user,
                'personnel': personnel,
                'schedule_type': 'daily',
                'time': '22:00 - 06:00',
                'status': 'aktif',
                'notes': 'Patroli tiap dua jam',
            },
        )

        Announcement.objects.update_or_create(
            rt=rt,
            title='Kerja Bakti Minggu Pagi',
            defaults={
                'user': rt_user,
                'content': 'Kerja bakti dimulai pukul 07.00. Mohon warga membawa peralatan seperlunya.',
                'author': rt_user.name,
                'priority': 'high',
            },
        )
        Feedback.objects.update_or_create(
            rt=rt,
            title='Lampu jalan Blok A',
            defaults={
                'user': residents[0][0],
                'author': residents[0][1].name,
                'content': 'Lampu jalan dekat Blok A No. 01 mati sejak kemarin malam.',
                'rating': 4,
            },
        )

        self.stdout.write(self.style.SUCCESS(
            'Data demo siap. Login RT: rt01@demo.local / DemoRT123!; warga: andi@demo.local / DemoRT123!'
        ))
