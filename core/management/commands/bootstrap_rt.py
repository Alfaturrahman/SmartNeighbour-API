from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import RT, RW, User


class Command(BaseCommand):
    help = 'Create the hidden RW owner and first RT account for RT-only mode.'

    def add_arguments(self, parser):
        parser.add_argument('--rt-name', required=True)
        parser.add_argument('--rt-email', required=True)
        parser.add_argument('--password', required=True)
        parser.add_argument('--area', default='')

    @transaction.atomic
    def handle(self, *args, **options):
        password = options['password']
        if len(password) < 8:
            raise CommandError('Password RT minimal 8 karakter.')

        if User.objects.filter(email=options['rt_email']).exists():
            raise CommandError('Email RT sudah terdaftar.')

        rw_user, _ = User.objects.get_or_create(
            email='internal-rw@rt.local',
            defaults={
                'name': 'Pemilik Internal',
                'role': 'rw',
                'is_active': False,
                'password': '',
            },
        )
        if rw_user.role != 'rw':
            raise CommandError('Email pemilik internal dipakai role lain.')

        rw, _ = RW.objects.get_or_create(
            user=rw_user,
            defaults={'name': 'Wilayah Internal', 'area': options['area']},
        )

        rt_user = User(
            email=options['rt_email'],
            name=options['rt_name'],
            role='rt',
            is_active=True,
        )
        rt_user.set_password(password)
        rt_user.save()
        RT.objects.create(
            name=options['rt_name'],
            user=rt_user,
            rw=rw,
            area=options['area'],
        )

        self.stdout.write(self.style.SUCCESS(
            'Akun RT dibuat. Gunakan email RT untuk masuk ke aplikasi.'
        ))
