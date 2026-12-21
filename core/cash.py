from decimal import Decimal
from secrets import token_urlsafe

from django.db import IntegrityError, transaction
from django.db.models import F, Q, Sum
from django.utils import timezone
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import CashAccount, CashTransaction, RT, RTStaff, User


def cash_scope(user):
    try:
        if user.role == 'rt':
            return user.rt_profile
        if user.role == 'staff' and user.staff_profile.position == 'bendahara':
            return user.staff_profile.rt
    except (RT.DoesNotExist, RTStaff.DoesNotExist):
        pass
    return None


def account_balance(account):
    totals = account.transactions.filter(status='posted').aggregate(
        incoming=Sum('amount', filter=Q(direction='in')),
        outgoing=Sum('amount', filter=Q(direction='out')),
    )
    return account.opening_balance + (totals['incoming'] or Decimal('0.00')) - (totals['outgoing'] or Decimal('0.00'))


class StaffInput(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    email = serializers.EmailField(max_length=255)
    position = serializers.ChoiceField(choices=['bendahara', 'sekretaris', 'penagih'], default='bendahara')

    def validate_email(self, value):
        value = value.strip().lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError('Email sudah terdaftar.')
        return value


class StaffSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source='user.name', read_only=True)
    email = serializers.EmailField(source='user.email', read_only=True)
    active = serializers.BooleanField(source='user.is_active', read_only=True)

    class Meta:
        model = RTStaff
        fields = ['id', 'name', 'email', 'position', 'active', 'created_at']


class StaffViewSet(viewsets.GenericViewSet):
    queryset = RTStaff.objects.all()
    serializer_class = StaffSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        rt = cash_scope(self.request.user) if self.request.user.role == 'rt' else None
        return RTStaff.objects.filter(rt=rt).select_related('user').order_by('id') if rt else RTStaff.objects.none()

    def list(self, request):
        if request.user.role != 'rt':
            return Response({'error': 'Hanya ketua RT yang dapat mengelola pengurus.'}, status=403)
        page = self.paginate_queryset(self.get_queryset())
        return self.get_paginated_response(self.get_serializer(page, many=True).data)

    def create(self, request):
        rt = cash_scope(request.user)
        if request.user.role != 'rt' or not rt:
            return Response({'error': 'Hanya ketua RT yang dapat mengelola pengurus.'}, status=403)
        serializer = StaffInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        password = token_urlsafe(18)
        try:
            with transaction.atomic():
                user = User(email=serializer.validated_data['email'], name=serializer.validated_data['name'], role='staff')
                user.set_password(password)
                user.save()
                staff = RTStaff.objects.create(rt=rt, user=user, position=serializer.validated_data['position'])
        except IntegrityError:
            return Response({'error': 'Email sudah terdaftar.'}, status=400)
        return Response({'staff': self.get_serializer(staff).data, 'password': password}, status=201)

    @action(detail=True, methods=['post'])
    def set_active(self, request, pk=None):
        if not isinstance(request.data.get('active'), bool):
            return Response({'error': 'Status aktif harus true atau false.'}, status=400)
        staff = self.get_object()
        staff.user.is_active = request.data['active']
        staff.user.auth_version = F('auth_version') + 1
        staff.user.save(update_fields=['is_active', 'auth_version'])
        staff.user.refresh_from_db()
        return Response(self.get_serializer(staff).data)

    @action(detail=True, methods=['post'])
    def reset_password(self, request, pk=None):
        staff = self.get_object()
        password = token_urlsafe(18)
        staff.user.set_password(password)
        staff.user.auth_version = F('auth_version') + 1
        staff.user.save(update_fields=['password', 'auth_version'])
        return Response({'password': password, 'email': staff.user.email})


class AccountInput(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    kind = serializers.ChoiceField(choices=['cash', 'bank'])
    opening_balance = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal('0.00'))


class AccountSerializer(serializers.ModelSerializer):
    balance = serializers.SerializerMethodField()

    class Meta:
        model = CashAccount
        fields = ['id', 'name', 'kind', 'opening_balance', 'balance', 'created_at']

    def get_balance(self, obj):
        return str(account_balance(obj))


class CashAccountViewSet(viewsets.GenericViewSet):
    queryset = CashAccount.objects.all()
    serializer_class = AccountSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        rt = cash_scope(self.request.user)
        return CashAccount.objects.filter(rt=rt).order_by('name', 'id') if rt else CashAccount.objects.none()

    def list(self, request):
        if not cash_scope(request.user):
            return Response({'error': 'Tidak memiliki akses kas.'}, status=403)
        page = self.paginate_queryset(self.get_queryset())
        return self.get_paginated_response(self.get_serializer(page, many=True).data)

    def create(self, request):
        rt = cash_scope(request.user)
        if request.user.role != 'rt' or not rt:
            return Response({'error': 'Hanya ketua RT yang dapat membuat akun kas.'}, status=403)
        serializer = AccountInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        name = serializer.validated_data['name'].strip()
        if CashAccount.objects.filter(rt=rt, name__iexact=name).exists():
            return Response({'error': 'Nama akun sudah digunakan.'}, status=400)
        try:
            account = CashAccount.objects.create(rt=rt, **{**serializer.validated_data, 'name': name})
        except IntegrityError:
            return Response({'error': 'Nama akun sudah digunakan.'}, status=400)
        return Response(self.get_serializer(account).data, status=201)


class CashInput(serializers.Serializer):
    idempotency_key = serializers.UUIDField()
    account = serializers.IntegerField(min_value=1)
    direction = serializers.ChoiceField(choices=['in', 'out'])
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=Decimal('0.01'))
    description = serializers.CharField(max_length=255)
    transaction_date = serializers.DateField()


class CashSerializer(serializers.ModelSerializer):
    account_name = serializers.CharField(source='account.name', read_only=True)
    created_by_name = serializers.SerializerMethodField()
    approved_by_name = serializers.SerializerMethodField()

    class Meta:
        model = CashTransaction
        fields = ['id', 'account', 'account_name', 'idempotency_key', 'direction', 'amount', 'description', 'transaction_date', 'status', 'created_by_name', 'approved_by_name', 'approved_at', 'reversal_reason', 'reversed_at', 'created_at']

    def get_created_by_name(self, obj):
        return obj.created_by.name or obj.created_by.email

    def get_approved_by_name(self, obj):
        return (obj.approved_by.name or obj.approved_by.email) if obj.approved_by else None


class CashTransactionViewSet(viewsets.GenericViewSet):
    queryset = CashTransaction.objects.all()
    serializer_class = CashSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        rt = cash_scope(self.request.user)
        return CashTransaction.objects.filter(rt=rt).select_related('account', 'created_by', 'approved_by') if rt else CashTransaction.objects.none()

    def list(self, request):
        if not cash_scope(request.user):
            return Response({'error': 'Tidak memiliki akses kas.'}, status=403)
        page = self.paginate_queryset(self.get_queryset())
        return self.get_paginated_response(self.get_serializer(page, many=True).data)

    def create(self, request):
        rt = cash_scope(request.user)
        if not rt:
            return Response({'error': 'Tidak memiliki akses kas.'}, status=403)
        serializer = CashInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with transaction.atomic():
            account = CashAccount.objects.select_for_update().filter(pk=data['account'], rt=rt).first()
            if not account:
                return Response({'error': 'Akun kas tidak ditemukan.'}, status=404)
            existing = CashTransaction.objects.filter(rt=rt, idempotency_key=data['idempotency_key']).first()
            if existing:
                if (existing.account_id, existing.direction, existing.amount, existing.description, existing.transaction_date, existing.created_by_id) != (account.id, data['direction'], data['amount'], data['description'], data['transaction_date'], request.user.id):
                    return Response({'error': 'Kunci transaksi sudah dipakai dengan data berbeda.'}, status=409)
                return Response(self.get_serializer(existing).data)
            try:
                with transaction.atomic():
                    item = CashTransaction.objects.create(rt=rt, account=account, idempotency_key=data['idempotency_key'], direction=data['direction'], amount=data['amount'], description=data['description'], transaction_date=data['transaction_date'], created_by=request.user, status='posted' if data['direction'] == 'in' else 'pending')
            except IntegrityError:
                return Response({'error': 'Kunci transaksi sudah dipakai. Periksa riwayat.'}, status=409)
        return Response(self.get_serializer(item).data, status=201)

    @action(detail=True, methods=['post'])
    def decide(self, request, pk=None):
        rt = cash_scope(request.user)
        if request.user.role != 'rt' or not rt:
            return Response({'error': 'Hanya ketua RT yang dapat menyetujui pengeluaran.'}, status=403)
        decision = request.data.get('decision')
        if decision not in ('approve', 'reject'):
            return Response({'error': 'Keputusan tidak valid.'}, status=400)
        with transaction.atomic():
            item = CashTransaction.objects.select_for_update().filter(pk=pk, rt=rt).first()
            if not item:
                return Response({'error': 'Transaksi tidak ditemukan.'}, status=404)
            if item.direction != 'out' or item.status != 'pending':
                return Response({'error': 'Transaksi sudah diproses.'}, status=409)
            account = CashAccount.objects.select_for_update().get(pk=item.account_id)
            if decision == 'approve' and account_balance(account) < item.amount:
                return Response({'error': 'Saldo tidak cukup untuk menyetujui pengeluaran.'}, status=400)
            item.status = 'posted' if decision == 'approve' else 'rejected'
            item.approved_by = request.user
            item.approved_at = timezone.now()
            item.save(update_fields=['status', 'approved_by', 'approved_at'])
        return Response(self.get_serializer(item).data)

    @action(detail=True, methods=['post'])
    def reverse(self, request, pk=None):
        rt = cash_scope(request.user)
        if request.user.role != 'rt' or not rt:
            return Response({'error': 'Hanya ketua RT yang dapat membatalkan transaksi.'}, status=403)
        reason = request.data.get('reason')
        if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 255:
            return Response({'error': 'Alasan pembatalan wajib diisi, maksimal 255 karakter.'}, status=400)
        with transaction.atomic():
            item = CashTransaction.objects.select_for_update().filter(pk=pk, rt=rt).first()
            if not item:
                return Response({'error': 'Transaksi tidak ditemukan.'}, status=404)
            if item.status != 'posted':
                return Response({'error': 'Hanya transaksi tercatat yang dapat dibatalkan.'}, status=409)
            account = CashAccount.objects.select_for_update().get(pk=item.account_id)
            if item.direction == 'in' and account_balance(account) < item.amount:
                return Response({'error': 'Pembatalan membuat saldo negatif.'}, status=400)
            item.status = 'reversed'
            item.reversal_reason = reason.strip()
            item.reversed_by = request.user
            item.reversed_at = timezone.now()
            item.save(update_fields=['status', 'reversal_reason', 'reversed_by', 'reversed_at'])
        return Response(self.get_serializer(item).data)
