from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import CashAccount, CashTransaction, Family, FeeInvoice, FeePaymentAllocation, Feedback, House, Resident, RT


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def dashboard_summary(request):
    if request.user.role != 'rt':
        return Response({'error': 'Ringkasan pengurus hanya tersedia untuk ketua RT.'}, status=403)
    try:
        rt = request.user.rt_profile
    except RT.DoesNotExist:
        return Response({'error': 'Akun belum terhubung ke RT.'}, status=403)

    zero = Decimal('0.00')
    residents = Resident.objects.filter(rt=rt)
    invoices = FeeInvoice.objects.filter(rt=rt)
    billed = invoices.aggregate(total=Sum('amount'))['total'] or zero
    paid = FeePaymentAllocation.objects.filter(invoice__rt=rt, payment__status='confirmed').aggregate(total=Sum('amount'))['total'] or zero
    accounts = CashAccount.objects.filter(rt=rt)
    entries = CashTransaction.objects.filter(rt=rt, status='posted')
    cash = None
    if accounts.exists():
        opening = accounts.aggregate(total=Sum('opening_balance'))['total'] or zero
        incoming = entries.filter(direction='in').aggregate(total=Sum('amount'))['total'] or zero
        outgoing = entries.filter(direction='out').aggregate(total=Sum('amount'))['total'] or zero
        cash = str(opening + incoming - outgoing)
    month = timezone.localdate().replace(day=1)
    monthly = entries.filter(transaction_date__gte=month, transaction_date__lte=timezone.localdate())
    return Response({
        'residents_total': residents.count(),
        'residents_active': residents.filter(status='aktif').count(),
        'houses_total': House.objects.filter(rt=rt).count(),
        'families_total': Family.objects.filter(rt=rt).count(),
        'feedback_pending': Feedback.objects.filter(rt=rt).filter(Q(reply__isnull=True) | Q(reply='')).count(),
        'invoices_total': invoices.count(),
        'dues_outstanding': str(billed - paid),
        'cash_balance': cash,
        'month_income': str(monthly.filter(direction='in').aggregate(total=Sum('amount'))['total'] or zero),
        'month_expense': str(monthly.filter(direction='out').aggregate(total=Sum('amount'))['total'] or zero),
    })
