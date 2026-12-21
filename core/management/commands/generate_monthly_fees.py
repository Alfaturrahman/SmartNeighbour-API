from datetime import date

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from core.models import FeeInvoice, FeeType, House


class Command(BaseCommand):
    help = 'Generate recurring monthly invoices for active fee types and houses.'

    def add_arguments(self, parser):
        parser.add_argument('--period', help='First day of the month, YYYY-MM-01. Defaults to the current month.')

    def handle(self, *args, **options):
        try:
            period = date.fromisoformat(options['period']) if options['period'] else timezone.localdate().replace(day=1)
            if period.day != 1:
                raise ValueError()
        except ValueError as exc:
            raise CommandError('Periode harus YYYY-MM-01.') from exc
        created = 0
        with transaction.atomic():
            for fee in FeeType.objects.filter(active=True).order_by('pk'):
                for house in House.objects.filter(rt=fee.rt).order_by('pk'):
                    _, was_created = FeeInvoice.objects.get_or_create(rt=fee.rt, house=house, fee_type=fee, period=period, defaults={'amount': fee.amount})
                    created += int(was_created)
        self.stdout.write(self.style.SUCCESS(f'{created} tagihan dibuat untuk {period:%Y-%m}.'))
