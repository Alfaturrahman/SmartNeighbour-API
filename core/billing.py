from datetime import date
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import FeeType, FeeInvoice, FeePayment, FeePaymentAllocation, House, Resident, RT, RTStaff


def actor_scope(user):
    try:
        if user.role == 'rt':
            return user.rt_profile, None
        if user.role == 'staff' and user.staff_profile.position in ('bendahara', 'penagih'):
            return user.staff_profile.rt, None
        if user.role == 'warga':
            resident = user.resident_profile
            if resident.rt_id and resident.family_id and resident.family.rt_id == resident.rt_id:
                return resident.rt, resident.family.house_id
    except (RT.DoesNotExist, RTStaff.DoesNotExist, Resident.DoesNotExist):
        pass
    return None, None


class FeeTypeSerializer(serializers.ModelSerializer):
    class Meta:
        model = FeeType
        fields = ['id', 'name', 'amount', 'active', 'created_at']
        read_only_fields = ['created_at']

    def validate_amount(self, amount):
        if amount <= 0:
            raise serializers.ValidationError('Nominal harus lebih besar dari nol.')
        return amount

    def validate_name(self, name):
        rt, _ = actor_scope(self.context['request'].user)
        matching = FeeType.objects.filter(rt=rt, name__iexact=name.strip())
        if self.instance:
            matching = matching.exclude(pk=self.instance.pk)
        if matching.exists():
            raise serializers.ValidationError('Jenis iuran sudah terdaftar.')
        return name.strip()


class InvoiceSerializer(serializers.ModelSerializer):
    house_number = serializers.CharField(source='house.number', read_only=True)
    fee_name = serializers.CharField(source='fee_type.name', read_only=True)
    paid = serializers.SerializerMethodField()
    outstanding = serializers.SerializerMethodField()

    class Meta:
        model = FeeInvoice
        fields = ['id', 'house', 'house_number', 'fee_type', 'fee_name', 'period', 'amount', 'paid', 'outstanding', 'created_at']

    def get_paid(self, obj):
        return str(obj.confirmed_total or Decimal('0.00'))

    def get_outstanding(self, obj):
        return str(obj.amount - (obj.confirmed_total or Decimal('0.00')))


class AllocationInput(serializers.Serializer):
    invoice = serializers.IntegerField(min_value=1)
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal('0.01'))


class PaymentInput(serializers.Serializer):
    idempotency_key = serializers.UUIDField()
    house = serializers.IntegerField(min_value=1)
    method = serializers.ChoiceField(choices=['cash', 'transfer'])
    note = serializers.CharField(max_length=255, required=False, allow_blank=True, default='')
    allocations = AllocationInput(many=True, allow_empty=False, max_length=120)

    def validate_allocations(self, allocations):
        ids = [item['invoice'] for item in allocations]
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError('Tagihan tidak boleh dicantumkan dua kali.')
        return allocations


class AllocationSerializer(serializers.ModelSerializer):
    fee_name = serializers.CharField(source='invoice.fee_type.name', read_only=True)
    period = serializers.DateField(source='invoice.period', read_only=True)

    class Meta:
        model = FeePaymentAllocation
        fields = ['invoice', 'fee_name', 'period', 'amount']


class PaymentSerializer(serializers.ModelSerializer):
    allocations = AllocationSerializer(many=True, read_only=True)
    house_number = serializers.CharField(source='house.number', read_only=True)
    created_by_name = serializers.SerializerMethodField()
    verified_by_name = serializers.SerializerMethodField()
    created_by_self = serializers.SerializerMethodField()

    class Meta:
        model = FeePayment
        fields = ['id', 'house', 'house_number', 'idempotency_key', 'method', 'status', 'note', 'created_at', 'verified_at', 'created_by_name', 'verified_by_name', 'created_by_self', 'reversal_reason', 'reversed_at', 'allocations']
        read_only_fields = fields

    def get_created_by_name(self, obj):
        return obj.created_by.name or obj.created_by.email

    def get_verified_by_name(self, obj):
        return (obj.verified_by.name or obj.verified_by.email) if obj.verified_by else None

    def get_created_by_self(self, obj):
        request = self.context.get('request')
        return bool(request and obj.created_by_id == request.user.id)


class FeeTypeViewSet(viewsets.ModelViewSet):
    queryset = FeeType.objects.all()
    serializer_class = FeeTypeSerializer
    permission_classes = [IsAuthenticated]
    http_method_names = ['get', 'post', 'patch', 'head', 'options']

    def get_queryset(self):
        rt, _ = actor_scope(self.request.user)
        authorized = bool(rt) and (self.request.user.role == 'rt' or (self.request.user.role == 'staff' and self.request.user.staff_profile.position == 'bendahara'))
        return FeeType.objects.filter(rt=rt).order_by('name', 'id') if rt and authorized else FeeType.objects.none()

    def perform_create(self, serializer):
        rt, _ = actor_scope(self.request.user)
        if not rt or self.request.user.role not in ('rt', 'staff') or (self.request.user.role == 'staff' and self.request.user.staff_profile.position != 'bendahara'):
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied('Hanya pengurus RT yang dapat mengelola iuran.')
        serializer.save(rt=rt)

    @action(detail=True, methods=['post'])
    def generate(self, request, pk=None):
        fee = self.get_object()
        if not fee.active:
            return Response({'error': 'Jenis iuran tidak aktif.'}, status=400)
        try:
            period = date.fromisoformat(request.data.get('period', ''))
            if period.day != 1:
                raise ValueError()
        except (ValueError, TypeError):
            return Response({'error': 'Periode harus berupa tanggal awal bulan YYYY-MM-01.'}, status=400)
        created = 0
        with transaction.atomic():
            for house in House.objects.filter(rt=fee.rt).order_by('pk'):
                _, was_created = FeeInvoice.objects.get_or_create(rt=fee.rt, house=house, fee_type=fee, period=period, defaults={'amount': fee.amount})
                created += int(was_created)
        return Response({'created': created, 'message': 'Tagihan yang sudah ada tidak dibuat ulang.'})


class FeeInvoiceViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = FeeInvoice.objects.all()
    serializer_class = InvoiceSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        rt, house_id = actor_scope(self.request.user)
        if not rt:
            return FeeInvoice.objects.none()
        queryset = FeeInvoice.objects.filter(rt=rt).select_related('house', 'fee_type').annotate(
            confirmed_total=Sum('allocations__amount', filter=Q(allocations__payment__status='confirmed'))
        ).order_by('-period', 'house__number', 'id')
        return queryset.filter(house_id=house_id) if self.request.user.role == 'warga' else queryset


class FeePaymentViewSet(viewsets.GenericViewSet):
    queryset = FeePayment.objects.all()
    serializer_class = PaymentSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        rt, house_id = actor_scope(self.request.user)
        if not rt:
            return FeePayment.objects.none()
        queryset = FeePayment.objects.filter(rt=rt).select_related('house', 'created_by', 'verified_by').prefetch_related('allocations__invoice__fee_type')
        return queryset.filter(house_id=house_id) if self.request.user.role == 'warga' else queryset

    def list(self, request):
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        if page is not None:
            return self.get_paginated_response(self.get_serializer(page, many=True).data)
        return Response(self.get_serializer(queryset, many=True).data)

    def retrieve(self, request, pk=None):
        return Response(self.get_serializer(self.get_object()).data)

    def create(self, request):
        serializer = PaymentInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        rt, resident_house = actor_scope(request.user)
        if not rt or (request.user.role == 'warga' and (resident_house != data['house'] or data['method'] != 'transfer')):
            return Response({'error': 'Tidak memiliki akses ke rumah atau metode pembayaran ini.'}, status=403)
        with transaction.atomic():
            house = House.objects.filter(pk=data['house'], rt=rt).first()
            if not house:
                return Response({'error': 'Rumah tidak ditemukan.'}, status=404)
            ids = sorted(item['invoice'] for item in data['allocations'])
            invoices = {item.id: item for item in FeeInvoice.objects.select_for_update().filter(id__in=ids, house=house, rt=rt).order_by('pk')}
            if len(invoices) != len(ids):
                return Response({'error': 'Ada tagihan yang tidak termasuk rumah ini.'}, status=400)
            existing = FeePayment.objects.filter(rt=rt, idempotency_key=data['idempotency_key']).first()
            if existing:
                actual = sorted((a.invoice_id, a.amount) for a in existing.allocations.all())
                requested = sorted((a['invoice'], a['amount']) for a in data['allocations'])
                if existing.house_id != house.id or existing.method != data['method'] or existing.note != data['note'] or existing.created_by_id != request.user.id or actual != requested:
                    return Response({'error': 'Kunci pembayaran sudah dipakai dengan data berbeda.'}, status=409)
                return Response(self.get_serializer(existing).data)
            for allocation in data['allocations']:
                invoice = invoices[allocation['invoice']]
                paid = invoice.allocations.filter(payment__status='confirmed').aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
                if allocation['amount'] > invoice.amount - paid:
                    return Response({'error': f'Pembayaran melebihi sisa tagihan {invoice.pk}.'}, status=400)
            try:
                with transaction.atomic():
                    payment = FeePayment.objects.create(rt=rt, house=house, idempotency_key=data['idempotency_key'], method=data['method'], note=data['note'], created_by=request.user, status='confirmed' if data['method'] == 'cash' else 'pending', verified_by=request.user if data['method'] == 'cash' else None, verified_at=timezone.now() if data['method'] == 'cash' else None)
                    FeePaymentAllocation.objects.bulk_create([FeePaymentAllocation(payment=payment, invoice=invoices[item['invoice']], amount=item['amount']) for item in data['allocations']])
            except IntegrityError:
                return Response({'error': 'Kunci pembayaran sudah dipakai. Periksa riwayat pembayaran.'}, status=409)
        return Response(self.get_serializer(payment).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def verify(self, request, pk=None):
        if request.user.role not in ('rt', 'staff') or not actor_scope(request.user)[0] or (request.user.role == 'staff' and request.user.staff_profile.position != 'bendahara'):
            return Response({'error': 'Hanya ketua atau bendahara yang dapat memverifikasi pembayaran.'}, status=403)
        decision = request.data.get('decision')
        if decision not in ('confirm', 'reject'):
            return Response({'error': 'Keputusan harus confirm atau reject.'}, status=400)
        rt, _ = actor_scope(request.user)
        with transaction.atomic():
            payment = FeePayment.objects.select_for_update().filter(pk=pk, rt=rt).first()
            if not payment:
                return Response({'error': 'Pembayaran tidak ditemukan.'}, status=404)
            if payment.status != 'pending':
                return Response({'error': 'Pembayaran sudah diproses.'}, status=409)
            allocations = list(payment.allocations.all().order_by('invoice_id'))
            invoices = {item.id: item for item in FeeInvoice.objects.select_for_update().filter(id__in=[a.invoice_id for a in allocations]).order_by('pk')}
            if decision == 'confirm':
                for allocation in allocations:
                    invoice = invoices[allocation.invoice_id]
                    paid = invoice.allocations.filter(payment__status='confirmed').aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
                    if allocation.amount > invoice.amount - paid:
                        return Response({'error': 'Sisa tagihan berubah. Pembayaran tidak dapat diverifikasi.'}, status=409)
            payment.status = 'confirmed' if decision == 'confirm' else 'rejected'
            payment.verified_by = request.user
            payment.verified_at = timezone.now()
            payment.save(update_fields=['status', 'verified_by', 'verified_at'])
        return Response(self.get_serializer(payment).data)

    @action(detail=True, methods=['post'])
    def reverse(self, request, pk=None):
        if request.user.role != 'rt':
            return Response({'error': 'Hanya pengurus RT yang dapat membatalkan pembayaran.'}, status=403)
        reason = request.data.get('reason')
        if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 255:
            return Response({'error': 'Alasan pembatalan wajib diisi, maksimal 255 karakter.'}, status=400)
        rt, _ = actor_scope(request.user)
        with transaction.atomic():
            payment = FeePayment.objects.select_for_update().filter(pk=pk, rt=rt).first()
            if not payment:
                return Response({'error': 'Pembayaran tidak ditemukan.'}, status=404)
            if payment.status != 'confirmed':
                return Response({'error': 'Hanya pembayaran diterima yang dapat dibatalkan.'}, status=409)
            invoice_ids = list(payment.allocations.values_list('invoice_id', flat=True))
            list(FeeInvoice.objects.select_for_update().filter(id__in=invoice_ids).order_by('pk'))
            payment.status = 'reversed'
            payment.reversal_reason = reason.strip()
            payment.reversed_by = request.user
            payment.reversed_at = timezone.now()
            payment.save(update_fields=['status', 'reversal_reason', 'reversed_by', 'reversed_at'])
        return Response(self.get_serializer(payment).data)
