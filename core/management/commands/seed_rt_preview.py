from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from core.models import (Announcement, Asset, AssetLoan, AssetMaintenance, CashAccount,
    CashTransaction, CommunityEvent, Family, FeeInvoice, FeePayment,
    FeePaymentAllocation, FeeType, Feedback, House, LetterRequest, RTStaff,
    Resident, ResidentMovement, SecurityPersonnel, SecuritySchedule, User)


class Command(BaseCommand):
    help = 'Create idempotent preview data for one RT account.'

    def add_arguments(self, parser):
        parser.add_argument('--email', required=True)

    @transaction.atomic
    def handle(self, *args, **options):
        try:
            chair = User.objects.get(email__iexact=options['email'], role='rt')
            rt = chair.rt_profile
        except (User.DoesNotExist, Exception) as error:
            raise CommandError('Akun ketua RT tidak ditemukan.') from error

        today = timezone.localdate()
        houses = []
        for number, owner in [('A-01', 'Keluarga Rahman'), ('A-02', 'Keluarga Sari'), ('B-04', 'Keluarga Budi')]:
            house, _ = House.objects.get_or_create(rt=rt, number=number, defaults={'address': f'Villa Muka Kuning Blok {number}', 'owner_name': owner})
            houses.append(house)
        families = []
        for house, number, head, occupancy in [(houses[0], '3273010101010001', 'Ari Rahman', 'owner'), (houses[1], '3273010101010002', 'Sari Wulandari', 'owner'), (houses[2], '3273010101010003', 'Budi Hartono', 'tenant')]:
            family, _ = Family.objects.get_or_create(rt=rt, number=number, defaults={'house': house, 'head_name': head, 'occupancy': occupancy})
            families.append(family)
        residents = []
        for family, name, phone, nik in [(families[0], 'Ari Rahman', '081200000101', '3273010101010001'), (families[0], 'Dina Rahman', '081200000102', '3273010101010002'), (families[1], 'Sari Wulandari', '081200000103', '3273010101010003'), (families[2], 'Budi Hartono', '081200000104', '3273010101010004')]:
            resident, _ = Resident.objects.get_or_create(rt=rt, ktp=nik, defaults={'name': name, 'phone': phone, 'address': family.house.address, 'status': 'aktif', 'kk': family.number, 'jumlah_keluarga': 2, 'kepala_keluarga': family.head_name, 'family': family})
            residents.append(resident)

        for name, email, position in [('Nina Bendahara', 'bendahara.rt08@preview.local', 'bendahara'), ('Rudi Sekretaris', 'sekretaris.rt08@preview.local', 'sekretaris'), ('Deni Penagih', 'penagih.rt08@preview.local', 'penagih')]:
            user, _ = User.objects.get_or_create(email=email, defaults={'name': name, 'role': 'staff', 'is_active': True})
            if not user.password:
                user.set_password('PreviewOnly123!')
                user.save()
            RTStaff.objects.get_or_create(rt=rt, user=user, defaults={'position': position})

        cash, _ = CashAccount.objects.get_or_create(rt=rt, name='Kas Tunai RT', defaults={'kind': 'cash', 'opening_balance': Decimal('750000')})
        bank, _ = CashAccount.objects.get_or_create(rt=rt, name='Bank RT', defaults={'kind': 'bank', 'opening_balance': Decimal('2500000')})
        for account, direction, amount, description, status in [(cash, 'in', '300000', 'Iuran kebersihan Januari', 'posted'), (bank, 'in', '500000', 'Sumbangan warga', 'posted'), (cash, 'out', '175000', 'Beli perlengkapan kerja bakti', 'posted'), (bank, 'out', '350000', 'Perbaikan lampu jalan', 'pending')]:
            if not CashTransaction.objects.filter(rt=rt, description=description).exists():
                CashTransaction.objects.create(rt=rt, account=account, idempotency_key=uuid4(), direction=direction, amount=Decimal(amount), description=description, transaction_date=today, status=status, created_by=chair, approved_by=chair if status == 'posted' and direction == 'out' else None, approved_at=timezone.now() if status == 'posted' and direction == 'out' else None)

        fees = []
        for name, amount in [('Kebersihan', '25000'), ('Keamanan', '50000')]:
            fee, _ = FeeType.objects.get_or_create(rt=rt, name=name, defaults={'amount': Decimal(amount), 'active': True})
            fees.append(fee)
        period = today.replace(day=1)
        invoices = []
        for house in houses:
            for fee in fees:
                invoice, _ = FeeInvoice.objects.get_or_create(rt=rt, house=house, fee_type=fee, period=period, defaults={'amount': fee.amount})
                invoices.append(invoice)
        paid_invoice = invoices[0]
        payment, _ = FeePayment.objects.get_or_create(rt=rt, house=paid_invoice.house, note='Pembayaran contoh terverifikasi', defaults={'idempotency_key': uuid4(), 'method': 'cash', 'status': 'confirmed', 'created_by': chair, 'verified_by': chair, 'verified_at': timezone.now()})
        FeePaymentAllocation.objects.get_or_create(payment=payment, invoice=paid_invoice, defaults={'amount': paid_invoice.amount})
        if not FeePayment.objects.filter(rt=rt, note='Transfer menunggu verifikasi').exists():
            FeePayment.objects.create(rt=rt, house=houses[1], idempotency_key=uuid4(), method='transfer', status='pending', note='Transfer menunggu verifikasi', created_by=chair)

        approved_defaults = {'requested_by': chair, 'purpose': 'Keperluan administrasi bank', 'status': 'approved', 'number': f'{today.year}/DOM/001', 'applicant_name': residents[0].name, 'applicant_nik': residents[0].ktp, 'applicant_address': residents[0].address, 'rt_name': rt.name, 'rt_area': rt.area or '', 'signer_name': chair.name or chair.email, 'reviewed_by': chair, 'reviewed_at': timezone.now()}
        LetterRequest.objects.get_or_create(rt=rt, resident=residents[0], kind='domicile', defaults=approved_defaults)
        LetterRequest.objects.get_or_create(rt=rt, resident=residents[1], kind='business', defaults={'requested_by': chair, 'purpose': 'Pengajuan usaha rumahan', 'applicant_name': residents[1].name, 'applicant_nik': residents[1].ktp, 'applicant_address': residents[1].address, 'rt_name': rt.name, 'rt_area': rt.area or ''})

        speaker, _ = Asset.objects.get_or_create(rt=rt, name='Pengeras suara', defaults={'quantity': 1, 'condition': 'good', 'notes': 'Untuk rapat dan pengumuman'})
        chairs, _ = Asset.objects.get_or_create(rt=rt, name='Kursi lipat', defaults={'quantity': 30, 'condition': 'repair', 'notes': 'Dua kursi perlu diperbaiki'})
        AssetLoan.objects.get_or_create(asset=speaker, resident=residents[0], returned_on=None, defaults={'idempotency_key': uuid4(), 'quantity': 1, 'borrowed_on': today, 'due_on': today + timedelta(days=2), 'created_by': chair})
        AssetMaintenance.objects.get_or_create(asset=chairs, description='Perbaikan kaki kursi nomor 03', performed_on=today - timedelta(days=7), defaults={'created_by': chair})

        for title, kind, days, location in [('Kerja Bakti Bulanan', 'work', 7, 'Taman RT 08'), ('Rapat Pengurus', 'meeting', 3, 'Pos RT 08')]:
            CommunityEvent.objects.get_or_create(rt=rt, title=title, defaults={'kind': kind, 'scheduled_at': timezone.now() + timedelta(days=days), 'location': location, 'description': 'Data contoh untuk peninjauan aplikasi.', 'created_by': chair})
        Announcement.objects.get_or_create(rt=rt, title='Kerja Bakti Minggu Pagi', defaults={'user': chair, 'content': 'Mulai pukul 07.00. Mohon membawa peralatan seperlunya.', 'author': chair.name or chair.email, 'priority': 'high'})
        Feedback.objects.get_or_create(rt=rt, title='Lampu jalan Blok A', defaults={'user': chair, 'author': residents[0].name, 'content': 'Lampu jalan dekat Blok A perlu diperiksa.', 'rating': 4, 'reply': 'Akan dijadwalkan perbaikan.', 'replied_by': chair.name or chair.email, 'replied_at': timezone.now()})
        guard, _ = SecurityPersonnel.objects.get_or_create(rw=rt.rw, name='Pak Joko RT 08', defaults={'phone': '081299990008', 'email': 'joko.rt08@preview.local', 'address': 'Pos RT 08', 'area': rt.name, 'status': 'aktif', 'notes': 'Shift malam'})
        SecuritySchedule.objects.get_or_create(rw=rt.rw, name=guard.name, date=today, shift='Malam', defaults={'user': chair, 'personnel': guard, 'schedule_type': 'daily', 'time': '22:00 - 06:00', 'status': 'aktif', 'notes': 'Patroli tiap dua jam'})
        departed, _ = Resident.objects.get_or_create(rt=rt, ktp='3273010101010099', defaults={'name': 'Warga Pindah Contoh', 'status': 'tidak aktif', 'kk': families[2].number, 'family': families[2]})
        if not ResidentMovement.objects.filter(rt=rt, resident=departed, kind='out').exists():
            ResidentMovement.objects.create(rt=rt, resident=departed, idempotency_key=uuid4(), kind='out', effective_on=today - timedelta(days=14), notes='Pindah domisili untuk data contoh.', status_before='aktif', status_after='tidak aktif', account_was_active=None, created_by=chair)
        self.stdout.write(self.style.SUCCESS(f'Data preview lengkap dibuat untuk {rt.name}.'))
