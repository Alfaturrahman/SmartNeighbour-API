from rest_framework import viewsets, status, serializers
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated, SAFE_METHODS
from rest_framework.exceptions import PermissionDenied
from rest_framework_simplejwt.tokens import RefreshToken
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.http import FileResponse
import base64
import binascii
from django.db import models as db_models
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.db.models.deletion import ProtectedError
from secrets import token_urlsafe
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.contrib.auth.hashers import make_password, check_password
from .models import User, RW, RT, House, Family, Resident, ResidentAccountChange, ResidentRegistrationRequest, Feedback, Announcement, SecuritySchedule, SecurityPersonnel
from .serializers import (
    UserSerializer, RWSerializer, RTSerializer, LoginSerializer, ResidentSerializer,
    HouseSerializer, FamilySerializer, FeedbackSerializer, FeedbackReplySerializer,
    AnnouncementSerializer, SecurityScheduleSerializer, SecurityPersonnelSerializer, RTCreateSerializer, ResidentCreateSerializer
)
from .scoping import household_rt


class IsRTOrRWForWrite(BasePermission):
    """Keep security data read-only for residents."""

    def has_permission(self, request, view):
        return request.method in SAFE_METHODS or request.user.role in {'rt', 'rw'}


def get_internal_rw(user):
    """Resolve the retained RW owner for RT-only operation."""
    try:
        if user.role == 'rw':
            return user.rw_profile
        if user.role == 'rt':
            return user.rt_profile.rw
    except AttributeError:
        pass
    raise serializers.ValidationError('Akun RT belum terhubung ke data wilayah internal.')


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def import_master_data(request, kind):
    if kind not in ('residents', 'security-personnel'):
        return Response({'error': 'Jenis data tidak didukung.'}, status=status.HTTP_404_NOT_FOUND)
    rt = household_rt(request.user)
    if not rt or (kind == 'security-personnel' and request.user.role != 'rt'):
        return Response({'error': 'Tidak memiliki izin mengimpor data ini.'}, status=status.HTTP_403_FORBIDDEN)
    rows = request.data.get('rows') if isinstance(request.data, dict) else None
    if not isinstance(rows, list) or not 1 <= len(rows) <= 500 or any(not isinstance(row, dict) for row in rows):
        return Response({'error': 'Kirim 1 sampai 500 baris data.'}, status=status.HTTP_400_BAD_REQUEST)
    result = {'created': 0, 'skipped': 0, 'errors': []}
    with transaction.atomic():
        for number, row in enumerate(rows, start=2):
            allowed = (('name', 'email', 'phone', 'address', 'status', 'ktp', 'kk', 'jumlah_keluarga', 'kepala_keluarga')
                       if kind == 'residents' else ('name', 'phone', 'email', 'address', 'area', 'status', 'notes'))
            payload = {key: row[key] for key in allowed if key in row and row[key] not in (None, '')}
            if kind == 'residents':
                invalid_identifiers = [field for field in ('ktp', 'kk') if field in payload and (not isinstance(payload[field], str) or len(payload[field]) != 16 or not payload[field].isdigit())]
                if invalid_identifiers:
                    result['errors'].append({'row': number, 'detail': {field: ['Harus terdiri dari 16 digit.'] for field in invalid_identifiers}})
                    continue
                email = str(payload.get('email', '')).strip()
                if email and (Resident.objects.filter(email__iexact=email).exists() or User.objects.filter(email__iexact=email).exists()):
                    result['skipped'] += 1
                    continue
                serializer = ResidentSerializer(data={**payload, 'rt': rt.pk})
            else:
                name = str(payload.get('name', '')).strip()
                phone = str(payload.get('phone', '')).strip()
                if name and phone and SecurityPersonnel.objects.filter(rw=rt.rw, name__iexact=name, phone=phone).exists():
                    result['skipped'] += 1
                    continue
                serializer = SecurityPersonnelSerializer(data=payload)
            if not serializer.is_valid():
                result['errors'].append({'row': number, 'detail': serializer.errors})
                continue
            if kind == 'residents':
                serializer.save(rt=rt)
            else:
                serializer.save(rw=rt.rw)
            result['created'] += 1
    return Response(result)

@api_view(['POST'])
@permission_classes([AllowAny])
def register_resident(request, rt_id):
    fields = ('name', 'email', 'phone', 'ktp', 'kk', 'birth_place', 'birth_date', 'occupation', 'marital_status', 'religion', 'gender', 'house_status', 'block_number', 'password')
    data = {field: str(request.data.get(field, '')).strip() for field in fields}
    data['email'] = data['email'].lower()
    if not all(data.values()):
        return Response({'error': 'Semua data pendaftaran wajib diisi.'}, status=400)
    if len(data['ktp']) != 16 or not data['ktp'].isascii() or not data['ktp'].isdigit() or len(data['kk']) != 16 or not data['kk'].isdigit():
        return Response({'error': 'NIK dan nomor KK harus 16 digit.'}, status=400)
    birth_date = parse_date(data['birth_date'])
    if not birth_date or birth_date > timezone.localdate():
        return Response({'error': 'Tanggal lahir tidak valid.'}, status=400)
    if data['marital_status'] not in {'suami', 'istri', 'janda', 'duda', 'anak'} or data['religion'] not in {'islam', 'kristen', 'katolik', 'hindu', 'buddha', 'konghucu', 'other'} or data['gender'] not in {'male', 'female'} or data['house_status'] not in {'owner', 'contract', 'boarding', 'other'}:
        return Response({'error': 'Pilihan data pendaftaran tidak valid.'}, status=400)
    documents = {}
    for field, label in (('kk_photo', 'foto KK'), ('ktp_photo', 'foto KTP')):
        encoded = str(request.data.get(field, ''))
        try:
            header, payload = encoded.split(',', 1)
            content_type = header.removeprefix('data:').removesuffix(';base64')
            if content_type not in {'image/jpeg', 'image/png', 'image/webp'}:
                raise ValueError
            binary = base64.b64decode(payload, validate=True)
            if not binary or len(binary) > 2 * 1024 * 1024:
                raise ValueError
        except (ValueError, binascii.Error):
            return Response({'error': f'{label} wajib berupa gambar JPG, PNG, atau WEBP maksimal 2 MB.'}, status=400)
        documents[field] = binary
        documents[f'{field}_type'] = content_type
    try:
        validate_password(data['password'])
    except DjangoValidationError as error:
        return Response({'error': ' '.join(error.messages)}, status=400)
    rt = RT.objects.filter(pk=rt_id).first()
    if not rt:
        return Response({'error': 'Link pendaftaran tidak valid.'}, status=404)
    if User.objects.filter(email__iexact=data['email']).exists() or Resident.objects.filter(rt=rt, email__iexact=data['email']).exists() or ResidentRegistrationRequest.objects.filter(rt=rt, email__iexact=data['email']).exists():
        return Response({'error': 'Email ini sudah terdaftar atau sedang menunggu verifikasi.'}, status=400)
    address = f'Perumahan Villa Muka Kuning RT 08, Blok {data["block_number"]}'
    ResidentRegistrationRequest.objects.create(rt=rt, **{**data, 'birth_date': birth_date, 'address': address, 'password': make_password(data['password'])}, **documents)
    return Response({'message': 'Pendaftaran diterima. Tunggu verifikasi pengurus RT.'}, status=201)


@api_view(['GET'])
@permission_classes([AllowAny])
def registration_rt(request, rt_id):
    rt = RT.objects.filter(pk=rt_id).values('id', 'name', 'area').first()
    return Response(rt or {'error': 'Link pendaftaran tidak valid.'}, status=200 if rt else 404)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def registration_requests(request):
    rt = household_rt(request.user)
    if not rt:
        return Response({'error': 'Tidak memiliki izin.'}, status=403)
    if request.method == 'GET':
        rows = ResidentRegistrationRequest.objects.filter(rt=rt).values('id', 'name', 'email', 'phone', 'address', 'ktp', 'kk', 'birth_place', 'birth_date', 'occupation', 'marital_status', 'religion', 'gender', 'house_status', 'block_number', 'status', 'created_at', 'rejection_reason')
        return Response(list(rows))
    decision = request.data.get('decision')
    if decision not in ('approve', 'reject'):
        return Response({'error': 'Permintaan tidak ditemukan atau sudah diproses.'}, status=404)
    with transaction.atomic():
        item = ResidentRegistrationRequest.objects.select_for_update().filter(pk=request.data.get('id'), rt=rt, status='pending').first()
        if not item:
            return Response({'error': 'Permintaan tidak ditemukan atau sudah diproses.'}, status=404)
        if decision == 'approve':
            if User.objects.filter(email__iexact=item.email).exists(): return Response({'error': 'Email sudah digunakan.'}, status=409)
            user = User(email=item.email, name=item.name, role='warga', is_active=True, password=item.password); user.save()
            Resident.objects.create(rt=rt, user=user, name=item.name, email=item.email, phone=item.phone, address=item.address, ktp=item.ktp, kk=item.kk, status='aktif', birth_place=item.birth_place, birth_date=item.birth_date, occupation=item.occupation, marital_status=item.marital_status, religion=item.religion, gender=item.gender, house_status=item.house_status, block_number=item.block_number, kk_photo=item.kk_photo, kk_photo_type=item.kk_photo_type, ktp_photo=item.ktp_photo, ktp_photo_type=item.ktp_photo_type)
        item.status = 'approved' if decision == 'approve' else 'rejected'; item.reviewed_by = request.user; item.reviewed_at = timezone.now(); item.rejection_reason = str(request.data.get('reason', '')).strip() if decision == 'reject' else ''; item.save()
    return Response({'message': 'Pendaftaran disetujui.' if decision == 'approve' else 'Pendaftaran ditolak.'})


@api_view(['POST'])
@permission_classes([AllowAny])
def login_view(request):
    """Login endpoint - returns JWT tokens"""
    # Fungsi buat login user, cek email & password terus return JWT token
    serializer = LoginSerializer(data=request.data)
    if serializer.is_valid():
        email = serializer.validated_data['email']
        password = serializer.validated_data['password']
        
        try:
            user = User.objects.get(email=email)
            
            # Verify password
            if not user.check_password(password):
                return Response({
                    'error': 'Password salah',
                    'detail': 'Email atau password tidak valid'
                }, status=status.HTTP_401_UNAUTHORIZED)
            
            # Check if user is active
            if not user.is_active:
                return Response({
                    'error': 'User tidak aktif',
                    'detail': 'Akun Anda telah dinonaktifkan. Hubungi administrator.'
                }, status=status.HTTP_403_FORBIDDEN)
            
            # Generate JWT tokens with proper user context
            refresh = RefreshToken()
            refresh['user_id'] = user.id
            refresh['email'] = user.email
            refresh['role'] = user.role
            refresh['auth_version'] = user.auth_version
            
            # Get access token from refresh token
            access = refresh.access_token
            access['user_id'] = user.id
            access['email'] = user.email
            access['role'] = user.role
            
            return Response({
                'access': str(access),
                'refresh': str(refresh),
                'user': UserSerializer(user).data,
                'message': 'Login berhasil'
            }, status=status.HTTP_200_OK)
            
        except User.DoesNotExist:
            return Response({
                'error': 'User tidak ditemukan',
                'detail': 'Email tidak terdaftar dalam sistem'
            }, status=status.HTTP_404_NOT_FOUND)
    
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET'])
@permission_classes([AllowAny])
def current_user(request):
    """Get current authenticated user from JWT token"""
    # Ambil data user yang lagi login dari token JWT yang dikirim
    auth_header = request.headers.get('Authorization', '')
    
    if not auth_header.startswith('Bearer '):
        return Response({
            'error': 'Token tidak ditemukan',
            'detail': 'Authorization header harus format: Bearer <token>'
        }, status=status.HTTP_401_UNAUTHORIZED)
    
    try:
        token_string = auth_header.split(' ')[1]
    except IndexError:
        return Response({
            'error': 'Format token salah',
            'detail': 'Authorization header harus format: Bearer <token>'
        }, status=status.HTTP_401_UNAUTHORIZED)
    
    try:
        from rest_framework_simplejwt.tokens import AccessToken
        from rest_framework_simplejwt.exceptions import TokenError, InvalidToken
        
        token = AccessToken(token_string)
        user_id = token.get('user_id')
        
        if not user_id:
            return Response({
                'error': 'Token tidak valid',
                'detail': 'user_id tidak ditemukan dalam token'
            }, status=status.HTTP_401_UNAUTHORIZED)
        
        try:
            user = User.objects.get(id=user_id, is_active=True)
            if token.get('auth_version', 0) != user.auth_version:
                return Response({'error': 'Sesi sudah tidak berlaku.'}, status=status.HTTP_401_UNAUTHORIZED)
            return Response(UserSerializer(user).data)
        except User.DoesNotExist:
            return Response({
                'error': 'User tidak ditemukan',
                'detail': f'User dengan ID {user_id} tidak ada atau tidak aktif'
            }, status=status.HTTP_404_NOT_FOUND)
            
    except (TokenError, InvalidToken) as e:
        return Response({
            'error': 'Token tidak valid atau expired',
            'detail': str(e)
        }, status=status.HTTP_401_UNAUTHORIZED)
    except Exception as e:
        import traceback
        return Response({
            'error': 'Internal server error',
            'detail': str(e),
            'traceback': traceback.format_exc() if request.GET.get('debug') else None
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['GET', 'POST'])
@permission_classes([AllowAny])
def verify_token(request):
    """Verify JWT token validity and return user data"""
    # Cek apakah token masih valid atau sudah expired
    auth_header = request.headers.get('Authorization', '')
    
    if not auth_header.startswith('Bearer '):
        return Response({
            'valid': False,
            'error': 'Token tidak ditemukan',
            'detail': 'Authorization header harus format: Bearer <token>'
        }, status=status.HTTP_401_UNAUTHORIZED)
    
    try:
        token_string = auth_header.split(' ')[1]
    except IndexError:
        return Response({
            'valid': False,
            'error': 'Format token salah'
        }, status=status.HTTP_401_UNAUTHORIZED)
    
    try:
        from rest_framework_simplejwt.tokens import AccessToken
        from rest_framework_simplejwt.exceptions import TokenError, InvalidToken
        
        token = AccessToken(token_string)
        user_id = token.get('user_id')
        
        if not user_id:
            return Response({
                'valid': False,
                'error': 'user_id tidak ditemukan dalam token'
            }, status=status.HTTP_401_UNAUTHORIZED)
        
        try:
            user = User.objects.get(id=user_id, is_active=True)
            if token.get('auth_version', 0) != user.auth_version:
                return Response({'valid': False, 'error': 'Sesi sudah tidak berlaku.'}, status=status.HTTP_401_UNAUTHORIZED)
            return Response({
                'valid': True,
                'user': UserSerializer(user).data,
                'token_payload': {
                    'user_id': user_id,
                    'email': token.get('email'),
                    'role': token.get('role'),
                    'exp': token.get('exp')
                }
            })
        except User.DoesNotExist:
            return Response({
                'valid': False,
                'error': f'User ID {user_id} tidak ditemukan atau tidak aktif'
            }, status=status.HTTP_404_NOT_FOUND)
            
    except (TokenError, InvalidToken) as e:
        return Response({
            'valid': False,
            'error': 'Token tidak valid atau expired',
            'detail': str(e)
        }, status=status.HTTP_401_UNAUTHORIZED)
    except Exception as e:
        import traceback
        return Response({
            'valid': False,
            'error': str(e),
            'traceback': traceback.format_exc() if request.GET.get('debug') else None
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['POST'])
@permission_classes([AllowAny])
def refresh_token_view(request):
    """Refresh access token using refresh token"""
    # Generate token baru kalau token lama udah mau expired
    refresh_token = request.data.get('refresh')
    
    if not refresh_token:
        return Response({
            'error': 'Refresh token tidak ditemukan',
            'detail': 'Field "refresh" diperlukan dalam request body'
        }, status=status.HTTP_400_BAD_REQUEST)
    
    try:
        from rest_framework_simplejwt.tokens import RefreshToken
        from rest_framework_simplejwt.exceptions import TokenError, InvalidToken
        
        # Validate refresh token
        token = RefreshToken(refresh_token)
        user_id = token.get('user_id')
        
        if not user_id:
            return Response({
                'error': 'Token tidak valid',
                'detail': 'user_id tidak ditemukan dalam token'
            }, status=status.HTTP_401_UNAUTHORIZED)
        
        # Verify user exists and is active
        try:
            user = User.objects.get(id=user_id, is_active=True)
            if token.get('auth_version', 0) != user.auth_version:
                return Response({'error': 'Sesi sudah tidak berlaku.'}, status=status.HTTP_401_UNAUTHORIZED)
        except User.DoesNotExist:
            return Response({
                'error': 'User tidak ditemukan atau tidak aktif'
            }, status=status.HTTP_404_NOT_FOUND)
        
        # Generate new access token
        access = token.access_token
        access['user_id'] = user.id
        access['email'] = user.email
        access['role'] = user.role
        
        return Response({
            'access': str(access),
            'message': 'Token berhasil di-refresh'
        }, status=status.HTTP_200_OK)
        
    except (TokenError, InvalidToken) as e:
        return Response({
            'error': 'Refresh token tidak valid atau expired',
            'detail': str(e)
        }, status=status.HTTP_401_UNAUTHORIZED)
    except Exception as e:
        import traceback
        return Response({
            'error': str(e),
            'traceback': traceback.format_exc() if request.data.get('debug') else None
        }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def change_password(request):
    current = request.data.get('old_password')
    new = request.data.get('new_password')
    if not isinstance(current, str) or not isinstance(new, str):
        return Response({'error': 'Sandi saat ini dan sandi baru wajib diisi.'}, status=400)
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=request.user.pk)
        if not user.check_password(current):
            return Response({'error': 'Sandi saat ini tidak benar.'}, status=400)
        if user.check_password(new):
            return Response({'error': 'Sandi baru harus berbeda dari sandi saat ini.'}, status=400)
        try:
            validate_password(new, user=user)
        except DjangoValidationError as exc:
            return Response({'error': ' '.join(exc.messages)}, status=400)
        user.set_password(new)
        user.auth_version += 1
        user.save(update_fields=['password', 'auth_version'])
    return Response({'message': 'Sandi berhasil diubah. Silakan masuk kembali.'})


class UserViewSet(viewsets.ReadOnlyModelViewSet):
    # Akun hanya dapat membaca profilnya sendiri.
    queryset = User.objects.all()
    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return User.objects.filter(pk=self.request.user.pk)
    
    @action(detail=False, methods=['get'])
    def stats(self, request):
        # Endpoint buat lihat statistik user (total, aktif, by role)
        users = self.get_queryset()
        total = users.count()
        active = users.filter(is_active=True).count()
        by_role = {
            'rw': users.filter(role='rw').count(),
            'rt': users.filter(role='rt').count(),
            'warga': users.filter(role='warga').count(),
        }
        return Response({
            'total': total,
            'active': active,
            'by_role': by_role
        })


class RWViewSet(viewsets.ModelViewSet):
    # API buat manage RW, include create RT dan reset password RT
    queryset = RW.objects.all()
    serializer_class = RWSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        # Filter data RW sesuai role user yang akses
        user = self.request.user
        if user.role == 'rw':
            # RW can only see their own profile
            try:
                return RW.objects.filter(user=user)
            except RW.DoesNotExist:
                return RW.objects.none()
        elif user.role == 'rt':
            # RT can see their RW
            try:
                rt = user.rt_profile
                return RW.objects.filter(id=rt.rw.id)
            except (RT.DoesNotExist, AttributeError):
                return RW.objects.none()
        return RW.objects.none()
    
    @action(detail=False, methods=['post'], permission_classes=[IsAuthenticated])
    def create_rt(self, request):
        """Endpoint untuk RW membuat akun RT baru"""
        # RW bisa bikin akun RT baru lengkap sama User-nya, password auto-generate
        # Verify user is RW
        if request.user.role != 'rw':
            return Response(
                {'error': 'Hanya RW yang dapat membuat akun RT'},
                status=status.HTTP_403_FORBIDDEN
            )
        
        try:
            rw = request.user.rw_profile
        except RW.DoesNotExist:
            return Response(
                {'error': 'RW profile tidak ditemukan'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        serializer = RTCreateSerializer(
            data=request.data,
            context={'rw': rw, 'request': request}
        )
        
        if serializer.is_valid():
            rt = serializer.save()
            generated_password = serializer.context.get('generated_password')
            
            return Response({
                'success': True,
                'message': 'RT berhasil dibuat',
                'data': {
                    'rt_id': rt.id,
                    'rt_name': rt.name,
                    'user_email': rt.user.email,
                    'generated_password': generated_password,
                    'note': 'Berikan email dan password ini ke RT untuk login'
                }
            }, status=status.HTTP_201_CREATED)
        
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'], permission_classes=[IsAuthenticated])
    def reset_password(self, request, pk=None):
        """Reset RT password - RW endpoint to generate new password for RT"""
        # RW bisa reset password RT kalau lupa, return password baru
        # Verify user is RW
        if request.user.role != 'rw':
            return Response(
                {'error': 'Hanya RW yang dapat reset password RT'},
                status=status.HTTP_403_FORBIDDEN
            )
        
        try:
            rw = request.user.rw_profile
        except RW.DoesNotExist:
            return Response(
                {'error': 'RW profile tidak ditemukan'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        try:
            rt = RT.objects.get(id=pk, rw=rw)
        except RT.DoesNotExist:
            return Response(
                {'error': 'RT tidak ditemukan atau bukan milik RW ini'},
                status=status.HTTP_404_NOT_FOUND
            )
        
        # Generate new password
        new_password = token_urlsafe(18)
        
        # Set new password to user
        rt.user.set_password(new_password)
        rt.user.auth_version = db_models.F('auth_version') + 1
        rt.user.save(update_fields=['password', 'auth_version'])
        
        return Response({
            'success': True,
            'message': 'Password RT berhasil direset',
            'data': {
                'rt_id': rt.id,
                'rt_name': rt.name,
                'user_email': rt.user.email,
                'new_password': new_password,
                'note': 'Berikan password baru ini ke RT untuk login'
            }
        }, status=status.HTTP_200_OK)


class RTViewSet(viewsets.ModelViewSet):
    # API buat manage RT, RW bisa lihat semua RT-nya, RT cuma lihat profile sendiri
    queryset = RT.objects.all()
    serializer_class = RTSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        # Filter RT sesuai role: RW lihat semua RT dibawahnya, RT cuma lihat diri sendiri
        user = self.request.user
        if user.role == 'rw':
            # RW can see all RT under them
            try:
                rw = user.rw_profile
                return RT.objects.filter(rw=rw)
            except RW.DoesNotExist:
                return RT.objects.none()
        elif user.role == 'rt':
            # RT can only see their own profile
            try:
                rt = user.rt_profile
                return RT.objects.filter(id=rt.id)
            except RT.DoesNotExist:
                return RT.objects.none()
        return RT.objects.none()
    
    @action(detail=False, methods=['post'], permission_classes=[IsAuthenticated])
    def create_resident(self, request):
        """Endpoint untuk RT membuat akun Warga baru"""
        # RT bisa daftarin warga baru, auto-create User sama generate password
        # Verify user is RT
        rt = household_rt(request.user)
        if not rt:
            return Response(
                {'error': 'Hanya RT yang dapat membuat akun Warga'},
                status=status.HTTP_403_FORBIDDEN
            )
        
        serializer = ResidentCreateSerializer(
            data=request.data,
            context={'rt': rt, 'request': request}
        )
        
        if serializer.is_valid():
            try:
                resident = serializer.save()
            except IntegrityError:
                return Response({'error': 'Email sudah terdaftar.'}, status=status.HTTP_400_BAD_REQUEST)
            generated_password = serializer.context.get('generated_password')
            
            return Response({
                'success': True,
                'message': 'Warga berhasil didaftarkan',
                'data': {
                    'resident_id': resident.id,
                    'resident_name': resident.name,
                    'user_email': resident.user.email,
                    'generated_password': generated_password,
                    'note': 'Berikan email dan password ini ke Warga untuk login'
                }
            }, status=status.HTTP_201_CREATED)
        
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'], permission_classes=[IsAuthenticated])
    def reset_password(self, request, pk=None):
        """Reset Resident password - RT endpoint to generate new password for Resident"""
        # RT bisa reset password warga kalau lupa, return password baru
        # Verify user is RT
        rt = household_rt(request.user)
        if not rt:
            return Response(
                {'error': 'Hanya RT yang dapat reset password Warga'},
                status=status.HTTP_403_FORBIDDEN
            )
        
        try:
            resident = Resident.objects.get(id=pk, rt=rt)
        except Resident.DoesNotExist:
            return Response(
                {'error': 'Warga tidak ditemukan atau bukan milik RT ini'},
                status=status.HTTP_404_NOT_FOUND
            )
        if not resident.user_id:
            return Response({'error': 'Warga ini belum memiliki akun login.'}, status=status.HTTP_400_BAD_REQUEST)
        
        # Generate new password
        new_password = token_urlsafe(18)
        
        # Set new password to user
        resident.user.set_password(new_password)
        resident.user.auth_version = db_models.F('auth_version') + 1
        resident.user.save(update_fields=['password', 'auth_version'])
        
        return Response({
            'success': True,
            'message': 'Password Warga berhasil direset',
            'data': {
                'resident_id': resident.id,
                'resident_name': resident.name,
                'user_email': resident.user.email,
                'new_password': new_password,
                'note': 'Berikan password baru ini ke Warga untuk login'
            }
        }, status=status.HTTP_200_OK)


class RTStaffOnly(BasePermission):
    def has_permission(self, request, view):
        return request.user.is_authenticated and bool(household_rt(request.user))


class HouseViewSet(viewsets.ModelViewSet):
    queryset = House.objects.all()
    serializer_class = HouseSerializer
    permission_classes = [IsAuthenticated, RTStaffOnly]

    def get_queryset(self):
        return House.objects.filter(rt=household_rt(self.request.user)).annotate(family_count=Count('families'))

    def perform_create(self, serializer):
        serializer.save(rt=household_rt(self.request.user))

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response({'error': 'Rumah masih memiliki KK. Pindahkan KK terlebih dahulu.'}, status=status.HTTP_409_CONFLICT)


class FamilyViewSet(viewsets.ModelViewSet):
    queryset = Family.objects.all()
    serializer_class = FamilySerializer
    permission_classes = [IsAuthenticated, RTStaffOnly]

    def get_queryset(self):
        return Family.objects.filter(rt=household_rt(self.request.user)).select_related('house').annotate(resident_count=Count('residents'))

    def perform_create(self, serializer):
        serializer.save(rt=household_rt(self.request.user))

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response({'error': 'KK masih memiliki anggota. Pindahkan anggota terlebih dahulu.'}, status=status.HTTP_409_CONFLICT)


class ResidentPermission(BasePermission):
    def has_permission(self, request, view):
        return request.method in SAFE_METHODS or request.user.role == 'rw' or bool(household_rt(request.user))


class ResidentViewSet(viewsets.ModelViewSet):
    # API buat manage data warga, auto-filter berdasarkan role (RW/RT/Warga)
    queryset = Resident.objects.all()
    serializer_class = ResidentSerializer
    permission_classes = [IsAuthenticated, ResidentPermission]

    def create(self, request, *args, **kwargs):
        rt = household_rt(request.user)
        if not rt:
            return Response({'error': 'Tidak memiliki izin menambah profil warga.'}, status=403)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        resident = serializer.save(rt=rt, user=None)
        return Response(self.get_serializer(resident).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def create_login(self, request, pk=None):
        rt = household_rt(request.user)
        if not rt:
            return Response({'error': 'Tidak memiliki izin membuat akun warga.'}, status=403)
        try:
            email = serializers.EmailField(max_length=255).run_validation(request.data.get('email')).strip().lower()
        except serializers.ValidationError:
            return Response({'error': 'Masukkan email yang valid.'}, status=400)
        password = token_urlsafe(18)
        try:
            with transaction.atomic():
                resident = Resident.objects.select_for_update().filter(pk=pk, rt=rt).first()
                if not resident:
                    return Response({'error': 'Warga tidak ditemukan.'}, status=404)
                if resident.user_id:
                    return Response({'error': 'Warga sudah memiliki akun login.'}, status=409)
                if User.objects.filter(email__iexact=email).exists():
                    return Response({'error': 'Email sudah digunakan akun lain.'}, status=400)
                user = User(email=email, name=resident.name, role='warga', is_active=resident.status == 'aktif')
                user.set_password(password)
                user.save()
                resident.user = user
                resident.email = email
                resident.save(update_fields=['user', 'email'])
                ResidentAccountChange.objects.create(rt=rt, resident=resident, active=user.is_active, reason='Pembuatan akun login', created_by=request.user)
        except IntegrityError:
            return Response({'error': 'Email sudah digunakan akun lain.'}, status=400)
        return Response({'email': email, 'password': password, 'active': user.is_active}, status=201)

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        with transaction.atomic():
            visible = self.get_object()
            resident = Resident.objects.select_for_update().get(pk=visible.pk)
            serializer = self.get_serializer(resident, data=request.data, partial=partial)
            serializer.is_valid(raise_exception=True)
            self.perform_update(serializer)
        return Response(serializer.data)

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response({'error': 'Warga memiliki riwayat yang harus dipertahankan.'}, status=status.HTTP_409_CONFLICT)

    @action(detail=True, methods=['post'])
    def login_status(self, request, pk=None):
        if request.user.role != 'rt' or not household_rt(request.user):
            return Response({'error': 'Hanya ketua RT yang dapat mengubah status login warga.'}, status=403)
        active, reason = request.data.get('active'), request.data.get('reason')
        if not isinstance(active, bool) or not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 255:
            return Response({'error': 'Status dan alasan wajib diisi, maksimal 255 karakter.'}, status=400)
        with transaction.atomic():
            resident = Resident.objects.select_for_update().filter(pk=pk, rt=household_rt(request.user)).first()
            if not resident:
                return Response({'error': 'Warga tidak ditemukan.'}, status=404)
            if not resident.user_id:
                return Response({'error': 'Warga belum memiliki akun login.'}, status=400)
            if active and resident.status != 'aktif':
                return Response({'error': 'Status warga harus aktif sebelum login diaktifkan.'}, status=400)
            user = User.objects.select_for_update().get(pk=resident.user_id)
            if user.role != 'warga':
                return Response({'error': 'Akun yang terhubung bukan akun warga.'}, status=400)
            if user.is_active != active:
                user.is_active = active
                user.auth_version += 1
                user.save(update_fields=['is_active', 'auth_version'])
                ResidentAccountChange.objects.create(rt=resident.rt, resident=resident, active=active, reason=reason.strip(), created_by=request.user)
        return Response({'active': user.is_active})
    
    def get_queryset(self):
        # Filter warga sesuai role: RW lihat semua, RT lihat warga di RT-nya, Warga cuma lihat diri sendiri
        queryset = Resident.objects.all()
        user = self.request.user
        
        # Data scoping based on user role
        if user.role == 'rw':
            # RW sees all residents under all their RTs
            try:
                rw = user.rw_profile
                rt_ids = RT.objects.filter(rw=rw).values_list('id', flat=True)
                queryset = queryset.filter(rt_id__in=rt_ids)
            except RT.DoesNotExist:
                queryset = queryset.none()
        elif user.role == 'rt':
            # RT only sees their own residents
            try:
                rt = user.rt_profile
                queryset = queryset.filter(rt=rt)
            except RT.DoesNotExist:
                queryset = queryset.none()
        elif user.role == 'staff' and household_rt(user):
            queryset = queryset.filter(rt=household_rt(user))
        elif user.role == 'warga':
            # Warga only sees themselves
            try:
                resident = user.resident_profile
                queryset = queryset.filter(id=resident.id)
            except Resident.DoesNotExist:
                queryset = queryset.none()
        else:
            queryset = queryset.none()
        
        # Apply filters
        status_filter = self.request.query_params.get('status', None)
        if status_filter:
            queryset = queryset.filter(status=status_filter)
            
        return queryset.order_by('-created_at')
    
    def perform_update(self, serializer):
        """Override update to check if user can edit this resident"""
        # Cek hak akses sebelum update: pastiin RT/RW cuma edit warga di wilayahnya
        user = self.request.user
        resident = serializer.instance
        new_status = serializer.validated_data.get('status', resident.status)
        if new_status != resident.status:
            raise serializers.ValidationError('Gunakan menu mutasi untuk mengubah status warga.')
        
        # RT can only update residents in their own RT
        if user.role == 'rt':
            try:
                rt = user.rt_profile
                if resident.rt != rt:
                    raise serializers.ValidationError("Anda hanya dapat mengedit warga di RT Anda sendiri.")
            except RT.DoesNotExist:
                raise serializers.ValidationError("User does not have an RT profile.")
        elif user.role == 'rw':
            # RW can update residents in their RTs
            try:
                rw = user.rw_profile
                if resident.rt.rw != rw:
                    raise serializers.ValidationError("Anda hanya dapat mengedit warga di RW Anda.")
            except Exception as e:
                raise serializers.ValidationError(f"Error: {str(e)}")
        
        serializer.save()
    
    @action(detail=False, methods=['get'])
    def stats(self, request):
        residents = self.get_queryset()
        total = residents.count()
        active = residents.filter(status='aktif').count()
        inactive = residents.filter(status='tidak aktif').count()
        return Response({
            'total': total,
            'active': active,
            'inactive': inactive
        })


class FeedbackViewSet(viewsets.ModelViewSet):
    # API buat feedback/keluhan warga, RT/RW bisa reply
    queryset = Feedback.objects.all()
    serializer_class = FeedbackSerializer
    permission_classes = [IsAuthenticated]
    
    def get_queryset(self):
        # Filter feedback sesuai role dan wilayah masing-masing
        user = self.request.user
        queryset = Feedback.objects.all()
        
        # Data scoping based on user role
        if user.role == 'warga':
            # Warga sees all feedback from their RT (for transparency)
            try:
                resident = user.resident_profile
                queryset = queryset.filter(rt=resident.rt)
            except Resident.DoesNotExist:
                queryset = queryset.none()
        elif user.role == 'rt':
            # RT sees feedback from their residents
            try:
                rt = user.rt_profile
                queryset = queryset.filter(rt=rt)
            except RT.DoesNotExist:
                queryset = queryset.none()
        elif user.role == 'rw':
            # RW sees all feedback from their RTs
            try:
                rw = user.rw_profile
                rt_ids = RT.objects.filter(rw=rw).values_list('id', flat=True)
                queryset = queryset.filter(rt_id__in=rt_ids)
            except RT.DoesNotExist:
                queryset = queryset.none()
        else:
            queryset = queryset.none()
        
        return queryset.order_by('-created_at')
    
    @action(detail=True, methods=['post'])
    def reply(self, request, pk=None):
        # RT/RW bisa kasih balasan ke feedback warga
        if request.user.role not in ('rt', 'rw'):
            raise PermissionDenied('Hanya pengurus yang dapat membalas feedback.')
        feedback = self.get_object()
        serializer = FeedbackReplySerializer(data=request.data)
        
        if serializer.is_valid():
            feedback.reply = serializer.validated_data['reply']
            feedback.replied_by = request.user.name or request.user.email
            feedback.replied_at = timezone.now()
            feedback.save()
            return Response(FeedbackSerializer(feedback).data)
        
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    
    @action(detail=False, methods=['get'])
    def stats(self, request):
        feedbacks = self.get_queryset()
        total = feedbacks.count()
        replied = feedbacks.filter(reply__isnull=False).exclude(reply='').count()
        unreplied = total - replied
        avg_rating = feedbacks.aggregate(db_models.Avg('rating'))['rating__avg'] or 0
        return Response({
            'total': total,
            'replied': replied,
            'unreplied': unreplied,
            'average_rating': round(avg_rating, 2)
        })
    
    def perform_create(self, serializer):
        """Override create to auto-set user and rt"""
        # Auto-set user dan RT saat buat feedback baru
        user = self.request.user
        
        # Auto-set RT based on user role if not provided
        rt = None
        if not rt:
            if user.role == 'rt':
                # RT creates feedback for their own RT
                try:
                    rt = user.rt_profile
                except RT.DoesNotExist:
                    pass
            elif user.role == 'warga':
                # For warga, find their RT from resident record
                try:
                    rt = user.resident_profile.rt
                except Resident.DoesNotExist:
                    pass
        
        # Save with user and rt
        if not rt:
            raise serializers.ValidationError('Akun belum terhubung ke RT.')
        serializer.save(user=user, rt=rt, author=user.name or user.email)

    def perform_destroy(self, instance):
        if instance.user_id != self.request.user.id:
            raise PermissionDenied('Anda hanya dapat menghapus feedback sendiri.')
        instance.delete()
    
    def perform_update(self, serializer):
        """Override update to check if user is the creator"""
        # Cek apakah user yang edit adalah pembuat feedback (biar ga edit punya orang)
        user = self.request.user
        feedback = serializer.instance
        
        # Check if user is the creator of this feedback
        if feedback.user != user:
            raise serializers.ValidationError("Anda hanya dapat mengedit feedback yang Anda buat sendiri.")
        
        serializer.save()


class AnnouncementViewSet(viewsets.ModelViewSet):
    # API buat pengumuman dari RT/RW, warga bisa lihat pengumuman di wilayahnya
    queryset = Announcement.objects.all()
    serializer_class = AnnouncementSerializer
    permission_classes = [IsAuthenticated]

    def perform_destroy(self, instance):
        if self.request.user.role not in ('rt', 'rw') or instance.user_id != self.request.user.id:
            raise PermissionDenied('Anda hanya dapat menghapus pengumuman sendiri.')
        instance.delete()
    
    def perform_create(self, serializer):
        """Override create to auto-set user, rt, and author from current user"""
        # Auto-set author dan RT saat bikin pengumuman baru
        user = self.request.user
        rt = None
        
        if user.role == 'rt':
            # RT creates announcements for their own RT
            try:
                rt = user.rt_profile
            except RT.DoesNotExist:
                raise serializers.ValidationError("User does not have an RT profile. Cannot create announcement.")
        elif user.role == 'rw':
            # RW can create announcements for any of their RTs
            try:
                rw = user.rw_profile
                rt_id = self.request.data.get('rt_id')
                
                if not rt_id:
                    raise serializers.ValidationError("RW must specify which RT this announcement is for (rt_id is required).")
                
                # Verify RT belongs to this RW
                rt = RT.objects.get(id=rt_id, rw=rw)
            except RT.DoesNotExist:
                raise serializers.ValidationError("RT tidak ditemukan atau tidak termasuk dalam RW Anda.")
            except Exception as e:
                raise serializers.ValidationError(f"Error: {str(e)}")
        else:
            raise serializers.ValidationError("Only RW and RT staff can create announcements.")
        
        # Auto-set author from user's name
        serializer.save(user=user, rt=rt, author=user.name or user.email)
    
    def perform_update(self, serializer):
        """Override update to maintain user, rt, and author - only creator can edit"""
        # Cek hak akses: cuma pembuat pengumuman yang bisa edit
        user = self.request.user
        announcement = serializer.instance
        rt = announcement.rt  # Keep existing RT by default
        author = announcement.author  # Keep original author
        
        # Check if user is the creator of this announcement
        if announcement.user != user:
            raise serializers.ValidationError("Anda hanya dapat mengedit pengumuman yang Anda buat sendiri.")
        
        if user.role == 'rt':
            try:
                rt = user.rt_profile
            except RT.DoesNotExist:
                raise serializers.ValidationError("User does not have an RT profile.")
        elif user.role == 'rw':
            # RW can update announcements for their RTs
            try:
                rw = user.rw_profile
                # Verify current announcement belongs to their RT
                if announcement.rt.rw != rw:
                    raise serializers.ValidationError("Anda tidak memiliki akses untuk mengubah pengumuman ini.")
            except Exception as e:
                raise serializers.ValidationError(f"Error: {str(e)}")
        
        serializer.save(user=user, rt=rt, author=author)
    
    def get_queryset(self):
        user = self.request.user
        queryset = Announcement.objects.all()
        
        # Data scoping based on user role
        if user.role == 'warga':
            # Warga sees announcements from their RT
            try:
                resident = user.resident_profile
                queryset = queryset.filter(rt=resident.rt)
            except Resident.DoesNotExist:
                queryset = queryset.none()
        elif user.role == 'rt':
            # RT sees announcements for their area
            try:
                rt = user.rt_profile
                # See their own announcements and RW announcements for their RW
                queryset = queryset.filter(rt=rt)
            except RT.DoesNotExist:
                queryset = queryset.none()
        elif user.role == 'rw':
            # RW sees all announcements from their RTs
            try:
                rw = user.rw_profile
                rt_ids = RT.objects.filter(rw=rw).values_list('id', flat=True)
                queryset = queryset.filter(rt_id__in=rt_ids)
            except RT.DoesNotExist:
                queryset = queryset.none()
        else:
            queryset = queryset.none()
        
        # Apply priority filter
        priority = self.request.query_params.get('priority', None)
        if priority:
            queryset = queryset.filter(priority=priority)
            
        return queryset.order_by('-created_at')
    
    @action(detail=False, methods=['get'])
    def latest(self, request):
        try:
            limit = max(1, min(int(request.query_params.get('limit', 5)), 20))
        except ValueError:
            return Response({'error': 'Limit harus berupa angka.'}, status=status.HTTP_400_BAD_REQUEST)
        announcements = self.get_queryset()[:limit]
        return Response({'results': self.get_serializer(announcements, many=True).data})

    @action(detail=False, methods=['get'])
    def stats(self, request):
        # Statistik pengumuman: total dan breakdown by priority (high/medium/low)
        total = Announcement.objects.count()
        by_priority = {
            'high': Announcement.objects.filter(priority='high').count(),
            'medium': Announcement.objects.filter(priority='medium').count(),
            'low': Announcement.objects.filter(priority='low').count(),
        }
        return Response({
            'total': total,
            'by_priority': by_priority
        })


class SecurityScheduleViewSet(viewsets.ModelViewSet):
    # API jadwal jaga keamanan, support 3 tipe: harian, mingguan, bulanan
    queryset = SecuritySchedule.objects.all()
    serializer_class = SecurityScheduleSerializer
    permission_classes = [IsAuthenticated, IsRTOrRWForWrite]
    
    def perform_create(self, serializer):
        """Auto-set RW from current user and link personnel by name"""
        # Auto-set RW dan link ke petugas keamanan by nama
        user = self.request.user
        rw = get_internal_rw(user)
        
        # Check if there are any active personnel
        active_personnel_count = SecurityPersonnel.objects.filter(rw=rw, status='aktif').count()
        if active_personnel_count == 0:
            raise serializers.ValidationError("Tidak ada petugas keamanan aktif. Tambahkan petugas di Master Data Keamanan terlebih dahulu.")
        
        # Link personnel by name if exists
        personnel = None
        personnel_name = serializer.validated_data.get('name')
        if personnel_name:
            try:
                personnel = SecurityPersonnel.objects.get(rw=rw, name=personnel_name, status='aktif')
            except SecurityPersonnel.DoesNotExist:
                raise serializers.ValidationError(f"Petugas '{personnel_name}' tidak ditemukan atau tidak aktif.")
        
        # Validate date ranges for weekly and monthly schedules
        schedule_type = serializer.validated_data.get('schedule_type', 'daily')
        if schedule_type in ['weekly', 'monthly']:
            start_date = serializer.validated_data.get('start_date')
            end_date = serializer.validated_data.get('end_date')
            
            if not start_date or not end_date:
                raise serializers.ValidationError("Tanggal mulai dan tanggal berakhir harus diisi untuk jadwal mingguan dan bulanan.")
            
            if start_date > end_date:
                raise serializers.ValidationError("Tanggal mulai harus lebih kecil atau sama dengan tanggal berakhir.")
            
            # Removed weekday validation for weekly schedules - now it's just a date range
            if schedule_type == 'monthly':
                if serializer.validated_data.get('month_day') is None:
                    raise serializers.ValidationError("Tanggal bulan harus diisi untuk jadwal bulanan.")
        
        serializer.save(user=user, rw=rw, personnel=personnel)
    
    def perform_update(self, serializer):
        """Update schedule and re-link personnel by name"""
        # Update jadwal dan re-link petugas kalau nama diubah
        rw = serializer.instance.rw
        
        # Link personnel by name if exists
        personnel = None
        personnel_name = serializer.validated_data.get('name', serializer.instance.name)
        if personnel_name:
            try:
                personnel = SecurityPersonnel.objects.get(rw=rw, name=personnel_name, status='aktif')
            except SecurityPersonnel.DoesNotExist:
                pass  # Name doesn't match any active personnel, that's OK
        
        # Validate date ranges for weekly and monthly schedules
        schedule_type = serializer.validated_data.get('schedule_type', serializer.instance.schedule_type)
        if schedule_type in ['weekly', 'monthly']:
            start_date = serializer.validated_data.get('start_date', serializer.instance.start_date)
            end_date = serializer.validated_data.get('end_date', serializer.instance.end_date)
            
            if not start_date or not end_date:
                raise serializers.ValidationError("Tanggal mulai dan tanggal berakhir harus diisi untuk jadwal mingguan dan bulanan.")
            
            if start_date > end_date:
                raise serializers.ValidationError("Tanggal mulai harus lebih kecil atau sama dengan tanggal berakhir.")
            
            # Removed weekday validation for weekly schedules - now it's just a date range
            if schedule_type == 'monthly':
                month_day = serializer.validated_data.get('month_day', serializer.instance.month_day)
                if month_day is None:
                    raise serializers.ValidationError("Tanggal bulan harus diisi untuk jadwal bulanan.")
        
        serializer.save(personnel=personnel)
    
    def get_queryset(self):
        # Filter jadwal keamanan sesuai wilayah user
        user = self.request.user
        queryset = SecuritySchedule.objects.all()
        
        # Data scoping based on user role
        if user.role == 'warga':
            # Warga sees schedules from their RT's RW
            try:
                resident = user.resident_profile
                rw = resident.rt.rw
                queryset = queryset.filter(rw=rw)
            except (Resident.DoesNotExist, AttributeError):
                queryset = queryset.none()
        elif user.role == 'rt':
            # RT sees schedules from their RW
            try:
                rt = user.rt_profile
                queryset = queryset.filter(rw=rt.rw)
            except RT.DoesNotExist:
                queryset = queryset.none()
        elif user.role == 'rw':
            # RW sees only their own schedules
            try:
                rw = user.rw_profile
                queryset = queryset.filter(rw=rw)
            except RT.DoesNotExist:
                queryset = queryset.none()
        else:
            queryset = queryset.none()
        
        # Apply filters
        shift = self.request.query_params.get('shift', None)
        date = self.request.query_params.get('date', None)
        
        if shift:
            queryset = queryset.filter(shift=shift)
        if date:
            queryset = queryset.filter(date=date)
            
        return queryset.order_by('date', 'shift')
    
    @action(detail=False, methods=['get'])
    def today(self, request):
        today = timezone.localdate()
        schedules = self.get_queryset().filter(status='aktif').filter(
            db_models.Q(schedule_type='daily', date=today)
            | db_models.Q(schedule_type='weekly', start_date__lte=today, end_date__gte=today)
            | db_models.Q(schedule_type='monthly', start_date__lte=today, end_date__gte=today, month_day=today.day)
        )
        return Response({'results': self.get_serializer(schedules, many=True).data})

    @action(detail=False, methods=['get'])
    def stats(self, request):
        # Statistik jadwal keamanan: total, aktif, dan breakdown per shift
        total = SecuritySchedule.objects.count()
        active = SecuritySchedule.objects.filter(status='aktif').count()
        by_shift = {
            'Pagi': SecuritySchedule.objects.filter(shift='Pagi').count(),
            'Siang': SecuritySchedule.objects.filter(shift='Siang').count(),
            'Malam': SecuritySchedule.objects.filter(shift='Malam').count(),
        }
        return Response({
            'total': total,
            'active': active,
            'by_shift': by_shift
        })


class SecurityPersonnelViewSet(viewsets.ModelViewSet):
    # API master data petugas keamanan, dikelola RT.
    queryset = SecurityPersonnel.objects.all()
    serializer_class = SecurityPersonnelSerializer
    permission_classes = [IsAuthenticated, IsRTOrRWForWrite]
    
    def perform_create(self, serializer):
        """Auto-set RW from current user"""
        # Auto-set RW saat RW bikin data petugas baru
        user = self.request.user
        rw = get_internal_rw(user)
        
        serializer.save(rw=rw)
    
    def get_queryset(self):
        """Only allow RW to see their own security personnel"""
        # Filter petugas: RW lihat petugas mereka, RT/Warga bisa lihat tapi read-only
        user = self.request.user
        queryset = SecurityPersonnel.objects.all()
        
        if user.role == 'rw':
            try:
                rw = user.rw_profile
                queryset = queryset.filter(rw=rw)
            except:
                queryset = queryset.none()
        else:
            # RT and Warga can view security personnel but from their RW
            try:
                if user.role == 'rt':
                    rt = user.rt_profile
                    queryset = queryset.filter(rw=rt.rw)
                elif user.role == 'warga':
                    resident = user.resident_profile
                    queryset = queryset.filter(rw=resident.rt.rw)
                else:
                    queryset = queryset.none()
            except:
                queryset = queryset.none()
        
        # Filter by status if provided in query params
        status_param = self.request.query_params.get('status', None)
        if status_param:
            queryset = queryset.filter(status=status_param)
        
        return queryset.order_by('name')
