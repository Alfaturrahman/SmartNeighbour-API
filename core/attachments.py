from django.db import transaction
from django.http import HttpResponse
from django.utils.http import content_disposition_header
from django.utils.text import get_valid_filename
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .billing import actor_scope
from .cash import cash_scope
from .models import CashTransaction, FeePayment, TransactionAttachment


MAX_BYTES = 1024 * 1024
MAX_FILES = 3


def parent_for(user, kind, pk, lock=False):
    if kind == 'fee':
        rt, house_id = actor_scope(user)
        if not rt:
            return None
        queryset = FeePayment.objects.filter(rt=rt, pk=pk)
        if user.role == 'warga':
            queryset = queryset.filter(house_id=house_id, created_by=user)
    elif kind == 'cash':
        rt = cash_scope(user)
        if not rt:
            return None
        queryset = CashTransaction.objects.filter(rt=rt, pk=pk)
    else:
        return None
    if lock:
        queryset = queryset.select_for_update()
    return queryset.first()


def file_kind(data):
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png', ('.png',)
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg', ('.jpg', '.jpeg')
    if data.startswith(b'%PDF-'):
        return 'application/pdf', ('.pdf',)
    return None, ()


@api_view(['GET', 'POST'])
@parser_classes([MultiPartParser, FormParser])
@permission_classes([IsAuthenticated])
def attachments(request, kind, pk):
    if request.method == 'GET':
        parent = parent_for(request.user, kind, pk)
        if not parent:
            return Response({'error': 'Transaksi tidak ditemukan atau akses ditolak.'}, status=404)
        files = parent.attachments.all().values('id', 'filename', 'content_type', 'size', 'created_at')
        return Response({'results': list(files)})

    upload = request.FILES.get('file')
    if not upload or upload.size == 0 or upload.size > MAX_BYTES:
        return Response({'error': 'Pilih file berukuran lebih dari 0 dan maksimal 1 MB.'}, status=400)
    data = upload.read(MAX_BYTES + 1)
    if not data or len(data) > MAX_BYTES:
        return Response({'error': 'Ukuran file maksimal 1 MB.'}, status=400)
    content_type, extensions = file_kind(data)
    original_name = upload.name.replace('\\', '/').split('/')[-1]
    try:
        filename = get_valid_filename(original_name)[:150]
    except Exception:
        return Response({'error': 'Nama file tidak valid.'}, status=400)
    if not content_type or not filename.lower().endswith(extensions):
        return Response({'error': 'Gunakan file PDF, PNG, atau JPG yang sesuai dengan isinya.'}, status=400)

    with transaction.atomic():
        parent = parent_for(request.user, kind, pk, lock=True)
        if not parent:
            return Response({'error': 'Transaksi tidak ditemukan atau akses ditolak.'}, status=404)
        if kind == 'fee' and (parent.method != 'transfer' or parent.status != 'pending'):
            return Response({'error': 'Bukti hanya dapat ditambahkan pada transfer yang menunggu verifikasi.'}, status=409)
        if kind == 'cash' and parent.status not in ('pending', 'posted'):
            return Response({'error': 'Lampiran tidak dapat ditambahkan pada transaksi yang sudah dibatalkan atau ditolak.'}, status=409)
        if parent.attachments.count() >= MAX_FILES:
            return Response({'error': 'Maksimal 3 lampiran per transaksi.'}, status=400)
        item = TransactionAttachment.objects.create(
            rt=parent.rt, fee_payment=parent if kind == 'fee' else None,
            cash_transaction=parent if kind == 'cash' else None, filename=filename,
            content_type=content_type, size=len(data), data=data, uploaded_by=request.user,
        )
    return Response({'id': item.id, 'filename': item.filename, 'content_type': item.content_type, 'size': item.size, 'created_at': item.created_at}, status=201)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def attachment_download(request, kind, pk, attachment_id):
    parent = parent_for(request.user, kind, pk)
    if not parent:
        return Response({'error': 'Transaksi tidak ditemukan atau akses ditolak.'}, status=404)
    item = parent.attachments.filter(pk=attachment_id).first()
    if not item:
        return Response({'error': 'Lampiran tidak ditemukan.'}, status=404)
    response = HttpResponse(bytes(item.data), content_type=item.content_type)
    response['Content-Disposition'] = content_disposition_header(True, item.filename)
    response['X-Content-Type-Options'] = 'nosniff'
    response['Cache-Control'] = 'private, no-store'
    return response
