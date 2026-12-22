from django.db import transaction
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import CommunityEvent, Resident, RT, RTStaff
from .scoping import household_rt


def event_rt(user):
    try:
        if user.role == 'rt':
            return user.rt_profile
        if user.role == 'staff':
            return user.staff_profile.rt
        if user.role == 'warga':
            return user.resident_profile.rt
    except (RT.DoesNotExist, RTStaff.DoesNotExist, Resident.DoesNotExist):
        pass
    return None


class EventSerializer(serializers.ModelSerializer):
    kind_label = serializers.CharField(source='get_kind_display', read_only=True)

    class Meta:
        model = CommunityEvent
        fields = ['id', 'title', 'kind', 'kind_label', 'scheduled_at', 'location', 'description', 'status', 'cancellation_reason', 'cancelled_at', 'created_at']
        read_only_fields = ['status', 'cancellation_reason', 'cancelled_at', 'created_at']


class EventViewSet(viewsets.GenericViewSet):
    queryset = CommunityEvent.objects.all()
    serializer_class = EventSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        rt = event_rt(self.request.user)
        return CommunityEvent.objects.filter(rt=rt) if rt else CommunityEvent.objects.none()

    def list(self, request):
        if not event_rt(request.user):
            return Response({'error': 'Akun belum terhubung ke RT.'}, status=403)
        page = self.paginate_queryset(self.get_queryset())
        return self.get_paginated_response(self.get_serializer(page, many=True).data)

    def create(self, request):
        rt = household_rt(request.user)
        if not rt:
            return Response({'error': 'Hanya ketua atau sekretaris yang dapat mengelola agenda.'}, status=403)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        event = serializer.save(rt=rt, created_by=request.user)
        return Response(self.get_serializer(event).data, status=201)

    def partial_update(self, request, pk=None):
        rt = household_rt(request.user)
        if not rt:
            return Response({'error': 'Hanya ketua atau sekretaris yang dapat mengelola agenda.'}, status=403)
        with transaction.atomic():
            event = CommunityEvent.objects.select_for_update().filter(pk=pk, rt=rt).first()
            if not event:
                return Response({'error': 'Agenda tidak ditemukan.'}, status=404)
            if event.status != 'scheduled':
                return Response({'error': 'Agenda yang dibatalkan tidak dapat diubah.'}, status=409)
            serializer = self.get_serializer(event, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            serializer.save()
        return Response(serializer.data)

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        rt = household_rt(request.user)
        if not rt:
            return Response({'error': 'Hanya ketua atau sekretaris yang dapat membatalkan agenda.'}, status=403)
        reason = request.data.get('reason')
        if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 255:
            return Response({'error': 'Alasan pembatalan wajib diisi, maksimal 255 karakter.'}, status=400)
        with transaction.atomic():
            event = CommunityEvent.objects.select_for_update().filter(pk=pk, rt=rt).first()
            if not event:
                return Response({'error': 'Agenda tidak ditemukan.'}, status=404)
            if event.status != 'scheduled':
                return Response({'error': 'Agenda sudah dibatalkan.'}, status=409)
            event.status = 'cancelled'
            event.cancellation_reason = reason.strip()
            event.cancelled_by = request.user
            event.cancelled_at = timezone.now()
            event.save(update_fields=['status', 'cancellation_reason', 'cancelled_by', 'cancelled_at'])
        return Response(self.get_serializer(event).data)
