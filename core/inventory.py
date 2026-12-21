from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import Asset, AssetLoan, AssetMaintenance, Resident
from .scoping import household_rt


class AssetSerializer(serializers.ModelSerializer):
    available = serializers.SerializerMethodField()

    class Meta:
        model = Asset
        fields = ['id', 'name', 'quantity', 'condition', 'notes', 'active', 'available', 'created_at']
        read_only_fields = ['available', 'created_at']

    def get_available(self, obj):
        return obj.quantity - (obj.loans.filter(returned_on__isnull=True).aggregate(total=Sum('quantity'))['total'] or 0)

    def validate_name(self, name):
        rt = household_rt(self.context['request'].user)
        matches = Asset.objects.filter(rt=rt, name__iexact=name.strip())
        if self.instance:
            matches = matches.exclude(pk=self.instance.pk)
        if matches.exists():
            raise serializers.ValidationError('Nama aset sudah terdaftar.')
        return name.strip()

    def validate_quantity(self, value):
        if value < 1:
            raise serializers.ValidationError('Jumlah minimal 1.')
        if self.instance:
            borrowed = self.instance.loans.filter(returned_on__isnull=True).aggregate(total=Sum('quantity'))['total'] or 0
            if value < borrowed:
                raise serializers.ValidationError('Jumlah tidak boleh kurang dari aset yang sedang dipinjam.')
        return value


class AssetViewSet(viewsets.GenericViewSet):
    queryset = Asset.objects.all()
    serializer_class = AssetSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        rt = household_rt(self.request.user)
        return Asset.objects.filter(rt=rt) if rt else Asset.objects.none()

    def list(self, request):
        if not household_rt(request.user):
            return Response({'error': 'Tidak memiliki akses inventaris.'}, status=403)
        page = self.paginate_queryset(self.get_queryset())
        return self.get_paginated_response(self.get_serializer(page, many=True).data)

    def create(self, request):
        rt = household_rt(request.user)
        if not rt:
            return Response({'error': 'Tidak memiliki akses inventaris.'}, status=403)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            with transaction.atomic():
                asset = serializer.save(rt=rt)
        except IntegrityError:
            return Response({'error': 'Nama aset sudah terdaftar.'}, status=400)
        return Response(self.get_serializer(asset).data, status=201)

    def partial_update(self, request, pk=None):
        rt = household_rt(request.user)
        if not rt:
            return Response({'error': 'Tidak memiliki akses inventaris.'}, status=403)
        with transaction.atomic():
            asset = Asset.objects.select_for_update().filter(pk=pk, rt=rt).first()
            if not asset:
                return Response({'error': 'Aset tidak ditemukan.'}, status=404)
            serializer = self.get_serializer(asset, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            try:
                with transaction.atomic():
                    serializer.save()
            except IntegrityError:
                return Response({'error': 'Nama aset sudah terdaftar.'}, status=400)
        return Response(serializer.data)


class LoanInput(serializers.Serializer):
    idempotency_key = serializers.UUIDField()
    asset = serializers.IntegerField(min_value=1)
    resident = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1)
    borrowed_on = serializers.DateField()
    due_on = serializers.DateField(required=False, allow_null=True)

    def validate(self, data):
        if data['borrowed_on'] > timezone.localdate():
            raise serializers.ValidationError('Tanggal peminjaman tidak boleh di masa depan.')
        if data.get('due_on') and data['due_on'] < data['borrowed_on']:
            raise serializers.ValidationError('Tanggal jatuh tempo tidak boleh sebelum peminjaman.')
        return data


class LoanSerializer(serializers.ModelSerializer):
    asset_name = serializers.CharField(source='asset.name', read_only=True)
    resident_name = serializers.CharField(source='resident.name', read_only=True)

    class Meta:
        model = AssetLoan
        fields = ['id', 'asset', 'asset_name', 'resident', 'resident_name', 'quantity', 'borrowed_on', 'due_on', 'returned_on', 'created_at']


class LoanViewSet(viewsets.GenericViewSet):
    queryset = AssetLoan.objects.all()
    serializer_class = LoanSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        rt = household_rt(self.request.user)
        return AssetLoan.objects.filter(asset__rt=rt).select_related('asset', 'resident') if rt else AssetLoan.objects.none()

    def list(self, request):
        if not household_rt(request.user):
            return Response({'error': 'Tidak memiliki akses inventaris.'}, status=403)
        page = self.paginate_queryset(self.get_queryset())
        return self.get_paginated_response(self.get_serializer(page, many=True).data)

    def create(self, request):
        rt = household_rt(request.user)
        if not rt:
            return Response({'error': 'Tidak memiliki akses inventaris.'}, status=403)
        serializer = LoanInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with transaction.atomic():
            asset = Asset.objects.select_for_update().filter(pk=data['asset'], rt=rt).first()
            resident = Resident.objects.filter(pk=data['resident'], rt=rt, status='aktif').first()
            if not asset or not resident:
                return Response({'error': 'Aset atau warga aktif tidak ditemukan di RT ini.'}, status=404)
            existing = AssetLoan.objects.filter(idempotency_key=data['idempotency_key']).first()
            if existing:
                if (existing.asset_id, existing.resident_id, existing.quantity, existing.borrowed_on, existing.due_on, existing.created_by_id) != (asset.id, resident.id, data['quantity'], data['borrowed_on'], data.get('due_on'), request.user.id):
                    return Response({'error': 'Kunci peminjaman sudah dipakai dengan data berbeda.'}, status=409)
                return Response(self.get_serializer(existing).data)
            if not asset.active or asset.condition != 'good':
                return Response({'error': 'Hanya aset aktif berkondisi baik yang dapat dipinjam.'}, status=400)
            borrowed = asset.loans.filter(returned_on__isnull=True).aggregate(total=Sum('quantity'))['total'] or 0
            if data['quantity'] > asset.quantity - borrowed:
                return Response({'error': 'Jumlah melebihi stok yang tersedia.'}, status=400)
            try:
                with transaction.atomic():
                    loan = AssetLoan.objects.create(asset=asset, resident=resident, created_by=request.user, idempotency_key=data['idempotency_key'], quantity=data['quantity'], borrowed_on=data['borrowed_on'], due_on=data.get('due_on'))
            except IntegrityError:
                return Response({'error': 'Kunci peminjaman sudah dipakai. Periksa riwayat.'}, status=409)
        return Response(self.get_serializer(loan).data, status=201)

    @action(detail=True, methods=['post'])
    def return_item(self, request, pk=None):
        rt = household_rt(request.user)
        if not rt:
            return Response({'error': 'Tidak memiliki akses inventaris.'}, status=403)
        date_field = serializers.DateField()
        try:
            returned_on = date_field.run_validation(request.data.get('returned_on'))
        except serializers.ValidationError:
            return Response({'error': 'Tanggal pengembalian tidak valid.'}, status=400)
        with transaction.atomic():
            loan = AssetLoan.objects.select_for_update().select_related('asset', 'resident').filter(pk=pk, asset__rt=rt).first()
            if not loan:
                return Response({'error': 'Peminjaman tidak ditemukan.'}, status=404)
            if loan.returned_on:
                return Response({'error': 'Peminjaman sudah dikembalikan.'}, status=409)
            if returned_on < loan.borrowed_on or returned_on > timezone.localdate():
                return Response({'error': 'Tanggal pengembalian harus di antara tanggal pinjam dan hari ini.'}, status=400)
            Asset.objects.select_for_update().get(pk=loan.asset_id)
            loan.returned_on = returned_on
            loan.returned_by = request.user
            loan.save(update_fields=['returned_on', 'returned_by'])
        return Response(self.get_serializer(loan).data)


class MaintenanceInput(serializers.Serializer):
    asset = serializers.IntegerField(min_value=1)
    description = serializers.CharField(max_length=255)
    performed_on = serializers.DateField()

    def validate_performed_on(self, value):
        if value > timezone.localdate():
            raise serializers.ValidationError('Tanggal pemeliharaan tidak boleh di masa depan.')
        return value


class MaintenanceSerializer(serializers.ModelSerializer):
    asset_name = serializers.CharField(source='asset.name', read_only=True)

    class Meta:
        model = AssetMaintenance
        fields = ['id', 'asset', 'asset_name', 'description', 'performed_on', 'created_at']


class MaintenanceViewSet(viewsets.GenericViewSet):
    queryset = AssetMaintenance.objects.all()
    serializer_class = MaintenanceSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        rt = household_rt(self.request.user)
        return AssetMaintenance.objects.filter(asset__rt=rt).select_related('asset') if rt else AssetMaintenance.objects.none()

    def list(self, request):
        if not household_rt(request.user):
            return Response({'error': 'Tidak memiliki akses inventaris.'}, status=403)
        page = self.paginate_queryset(self.get_queryset())
        return self.get_paginated_response(self.get_serializer(page, many=True).data)

    def create(self, request):
        rt = household_rt(request.user)
        if not rt:
            return Response({'error': 'Tidak memiliki akses inventaris.'}, status=403)
        serializer = MaintenanceInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        asset = Asset.objects.filter(pk=data['asset'], rt=rt).first()
        if not asset:
            return Response({'error': 'Aset tidak ditemukan.'}, status=404)
        record = AssetMaintenance.objects.create(asset=asset, description=data['description'], performed_on=data['performed_on'], created_by=request.user)
        return Response(self.get_serializer(record).data, status=201)
