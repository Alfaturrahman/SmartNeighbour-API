from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import Resident, ResidentMovement, User
from .scoping import household_rt


class MovementInput(serializers.Serializer):
    idempotency_key = serializers.UUIDField()
    resident = serializers.IntegerField(min_value=1)
    kind = serializers.ChoiceField(choices=['in', 'out', 'birth', 'death'])
    effective_on = serializers.DateField()
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True, default='')

    def validate_effective_on(self, value):
        if value > timezone.localdate():
            raise serializers.ValidationError('Tanggal mutasi tidak boleh di masa depan.')
        return value


class MovementSerializer(serializers.ModelSerializer):
    resident_name = serializers.CharField(source='resident.name', read_only=True)
    kind_label = serializers.CharField(source='get_kind_display', read_only=True)
    created_by_name = serializers.SerializerMethodField()

    class Meta:
        model = ResidentMovement
        fields = ['id', 'resident', 'resident_name', 'kind', 'kind_label', 'effective_on', 'notes', 'status_before', 'status_after', 'created_by_name', 'created_at', 'reversed_at', 'reversal_reason']
        read_only_fields = fields

    def get_created_by_name(self, obj):
        return obj.created_by.name or obj.created_by.email


class MovementViewSet(viewsets.GenericViewSet):
    queryset = ResidentMovement.objects.all()
    serializer_class = MovementSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        rt = household_rt(self.request.user)
        return ResidentMovement.objects.filter(rt=rt).select_related('resident', 'created_by') if rt else ResidentMovement.objects.none()

    def list(self, request):
        if not household_rt(request.user):
            return Response({'error': 'Tidak memiliki akses mutasi warga.'}, status=403)
        page = self.paginate_queryset(self.get_queryset())
        return self.get_paginated_response(self.get_serializer(page, many=True).data)

    def create(self, request):
        rt = household_rt(request.user)
        if not rt:
            return Response({'error': 'Tidak memiliki akses mutasi warga.'}, status=403)
        serializer = MovementInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with transaction.atomic():
            resident = Resident.objects.select_for_update().filter(pk=data['resident'], rt=rt).first()
            if not resident:
                return Response({'error': 'Warga tidak ditemukan di RT ini.'}, status=404)
            existing = ResidentMovement.objects.filter(idempotency_key=data['idempotency_key']).first()
            if existing:
                actual = (existing.resident_id, existing.kind, existing.effective_on, existing.notes, existing.created_by_id)
                wanted = (resident.id, data['kind'], data['effective_on'], data['notes'], request.user.id)
                if actual != wanted:
                    return Response({'error': 'Kunci mutasi sudah dipakai dengan data berbeda.'}, status=409)
                return Response(self.get_serializer(existing).data)
            latest = resident.movements.filter(reversed_at__isnull=True).order_by('-effective_on', '-created_at', '-id').first()
            if latest and data['effective_on'] < latest.effective_on:
                return Response({'error': 'Tanggal mutasi tidak boleh lebih awal dari mutasi terakhir.'}, status=400)
            if data['kind'] == 'birth' and latest:
                return Response({'error': 'Kelahiran hanya dapat dicatat sebagai mutasi pertama.'}, status=400)
            if data['kind'] == 'in' and latest and latest.kind == 'death':
                return Response({'error': 'Batalkan catatan kematian terlebih dahulu jika terjadi kesalahan.'}, status=400)
            if data['kind'] == 'in' and resident.status == 'aktif' and latest:
                return Response({'error': 'Warga sudah berstatus aktif.'}, status=400)
            if data['kind'] in ('out', 'death') and resident.status != 'aktif':
                return Response({'error': 'Warga sudah berstatus tidak aktif.'}, status=400)
            if data['kind'] == 'birth' and resident.status != 'aktif':
                return Response({'error': 'Profil kelahiran harus berstatus aktif.'}, status=400)

            before = resident.status
            after = 'tidak aktif' if data['kind'] in ('out', 'death') else 'aktif'
            was_active = None
            version_after = None
            if data['kind'] in ('out', 'death') and resident.user_id:
                account = User.objects.select_for_update().get(pk=resident.user_id)
                if account.role != 'warga':
                    return Response({'error': 'Akun yang terhubung bukan akun warga.'}, status=400)
                was_active = account.is_active
                account.is_active = False
                account.auth_version += 1
                account.save(update_fields=['is_active', 'auth_version'])
                version_after = account.auth_version
            try:
                with transaction.atomic():
                    movement = ResidentMovement.objects.create(rt=rt, resident=resident, idempotency_key=data['idempotency_key'], kind=data['kind'], effective_on=data['effective_on'], notes=data['notes'], status_before=before, status_after=after, account_was_active=was_active, account_version_after=version_after, created_by=request.user)
            except IntegrityError:
                transaction.set_rollback(True)
                return Response({'error': 'Kunci mutasi sudah dipakai. Periksa riwayat.'}, status=409)
            resident.status = after
            resident.save(update_fields=['status'])
        return Response(self.get_serializer(movement).data, status=201)

    @action(detail=True, methods=['post'])
    def reverse(self, request, pk=None):
        rt = household_rt(request.user)
        if not rt:
            return Response({'error': 'Tidak memiliki akses mutasi warga.'}, status=403)
        reason = request.data.get('reason')
        if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 255:
            return Response({'error': 'Alasan pembatalan wajib diisi, maksimal 255 karakter.'}, status=400)
        with transaction.atomic():
            movement = ResidentMovement.objects.select_for_update().filter(pk=pk, rt=rt).first()
            if not movement:
                return Response({'error': 'Mutasi tidak ditemukan.'}, status=404)
            resident = Resident.objects.select_for_update().get(pk=movement.resident_id, rt=rt)
            latest = resident.movements.filter(reversed_at__isnull=True).order_by('-effective_on', '-created_at', '-id').first()
            if movement.reversed_at or not latest or latest.pk != movement.pk:
                return Response({'error': 'Hanya mutasi terakhir yang dapat dibatalkan.'}, status=409)
            if resident.status != movement.status_after:
                return Response({'error': 'Status warga telah berubah; periksa data sebelum pembatalan.'}, status=409)
            if movement.status_before == 'tidak aktif' and resident.user_id:
                account = User.objects.select_for_update().get(pk=resident.user_id)
                if account.is_active:
                    account.is_active = False
                    account.auth_version += 1
                    account.save(update_fields=['is_active', 'auth_version'])
            elif movement.account_was_active and resident.user_id:
                account = User.objects.select_for_update().get(pk=resident.user_id)
                if not account.is_active and account.auth_version == movement.account_version_after:
                    account.is_active = True
                    account.auth_version += 1
                    account.save(update_fields=['is_active', 'auth_version'])
            resident.status = movement.status_before
            resident.save(update_fields=['status'])
            movement.reversed_by = request.user
            movement.reversed_at = timezone.now()
            movement.reversal_reason = reason.strip()
            movement.save(update_fields=['reversed_by', 'reversed_at', 'reversal_reason'])
        return Response(self.get_serializer(movement).data)
