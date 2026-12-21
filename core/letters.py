from django.db import transaction
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import LetterRequest, LetterSequence, Resident, RT
from .scoping import household_rt


class LetterInput(serializers.Serializer):
    kind = serializers.ChoiceField(choices=['domicile', 'business', 'skck', 'other'])
    purpose = serializers.CharField(max_length=1000)


class LetterSerializer(serializers.ModelSerializer):
    kind_label = serializers.CharField(source='get_kind_display', read_only=True)

    class Meta:
        model = LetterRequest
        fields = ['id', 'kind', 'kind_label', 'purpose', 'status', 'rejection_reason', 'number', 'applicant_name', 'applicant_nik', 'applicant_address', 'rt_name', 'rt_area', 'signer_name', 'reviewed_at', 'created_at']
        read_only_fields = fields


class LetterViewSet(viewsets.GenericViewSet):
    queryset = LetterRequest.objects.all()
    serializer_class = LetterSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        try:
            if user.role == 'rt':
                return LetterRequest.objects.filter(rt=user.rt_profile)
            if user.role == 'staff' and household_rt(user):
                return LetterRequest.objects.filter(rt=household_rt(user))
            if user.role == 'warga':
                return LetterRequest.objects.filter(requested_by=user, resident=user.resident_profile)
        except (RT.DoesNotExist, Resident.DoesNotExist):
            pass
        return LetterRequest.objects.none()

    def list(self, request):
        if request.user.role not in ('rt', 'warga') and not household_rt(request.user):
            return Response({'error': 'Tidak memiliki akses persuratan.'}, status=403)
        page = self.paginate_queryset(self.get_queryset())
        return self.get_paginated_response(self.get_serializer(page, many=True).data)

    def retrieve(self, request, pk=None):
        return Response(self.get_serializer(self.get_object()).data)

    def create(self, request):
        if request.user.role != 'warga':
            return Response({'error': 'Pengajuan surat dilakukan oleh warga.'}, status=403)
        try:
            resident = request.user.resident_profile
        except Resident.DoesNotExist:
            return Response({'error': 'Akun belum terhubung ke profil warga.'}, status=400)
        if not resident.rt_id or resident.status != 'aktif':
            return Response({'error': 'Profil warga harus aktif dan terhubung ke RT.'}, status=400)
        serializer = LetterInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        letter = LetterRequest.objects.create(rt=resident.rt, resident=resident, requested_by=request.user, applicant_name=resident.name, applicant_nik=resident.ktp or '', applicant_address=resident.address or '', **serializer.validated_data)
        return Response(self.get_serializer(letter).data, status=201)

    @action(detail=True, methods=['post'])
    def decide(self, request, pk=None):
        if request.user.role != 'rt':
            return Response({'error': 'Hanya ketua RT yang dapat memutuskan pengajuan.'}, status=403)
        decision = request.data.get('decision')
        reason = request.data.get('reason', '')
        if decision not in ('approve', 'reject') or not isinstance(reason, str) or len(reason.strip()) > 255 or (decision == 'reject' and not reason.strip()):
            return Response({'error': 'Keputusan tidak valid atau alasan penolakan belum diisi.'}, status=400)
        try:
            rt = request.user.rt_profile
        except RT.DoesNotExist:
            return Response({'error': 'Akun belum terhubung ke RT.'}, status=403)
        with transaction.atomic():
            letter = LetterRequest.objects.select_for_update().filter(pk=pk, rt=rt).first()
            if not letter:
                return Response({'error': 'Pengajuan tidak ditemukan.'}, status=404)
            if letter.status != 'pending':
                return Response({'error': 'Pengajuan sudah diproses.'}, status=409)
            if decision == 'approve':
                year = timezone.localdate().year
                LetterSequence.objects.get_or_create(rt=rt, year=year)
                sequence = LetterSequence.objects.select_for_update().get(rt=rt, year=year)
                sequence.last_number += 1
                sequence.save(update_fields=['last_number'])
                letter.number = f'{sequence.last_number:03d}/RT/{year}'
                letter.rt_name = rt.name
                letter.rt_area = rt.area or ''
                letter.signer_name = request.user.name or request.user.email
                letter.status = 'approved'
            else:
                letter.status = 'rejected'
                letter.rejection_reason = reason.strip()
            letter.reviewed_by = request.user
            letter.reviewed_at = timezone.now()
            letter.save(update_fields=['status', 'rejection_reason', 'number', 'rt_name', 'rt_area', 'signer_name', 'reviewed_by', 'reviewed_at'])
        return Response(self.get_serializer(letter).data)
