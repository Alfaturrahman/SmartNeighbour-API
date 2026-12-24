from django.db import models
from django.contrib.auth.hashers import make_password, check_password

class User(models.Model):
    # Model custom User buat authentication, support 3 role: RW, RT, Warga
    ROLE_CHOICES = [
        ('rw', 'Rukun Warga'),
        ('rt', 'Rukun Tetangga'),
        ('staff', 'Pengurus RT'),
        ('warga', 'Warga/Resident'),
    ]
    
    email = models.EmailField(max_length=255, unique=True)
    password = models.CharField(max_length=255)
    name = models.CharField(max_length=200, null=True, blank=True)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES)
    is_active = models.BooleanField(default=True)
    auth_version = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'users'
        
    def __str__(self):
        return f"{self.email} ({self.get_role_display()})"
    
    def set_password(self, raw_password):
        # Hash password sebelum disimpan ke database
        self.password = make_password(raw_password)
        
    def check_password(self, raw_password):
        # Verifikasi password yang diinput dengan yang di database
        return check_password(raw_password, self.password)
    
    # Required for Django authentication system compatibility
    @property
    def is_anonymous(self):
        return False
    
    @property
    def is_authenticated(self):
        return True


class RW(models.Model):
    """Rukun Warga - Community Head"""
    # Model buat data RW (level tertinggi), one-to-one dengan User role 'rw'
    name = models.CharField(max_length=200)
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='rw_profile')
    area = models.CharField(max_length=255, null=True, blank=True)
    phone = models.CharField(max_length=20, null=True, blank=True)
    address = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'rw'
    
    def __str__(self):
        return f"RW: {self.name}"


class RT(models.Model):
    """Rukun Tetangga - Smaller unit head under RW"""
    # Model buat data RT (dibawah RW), one-to-one dengan User role 'rt'
    name = models.CharField(max_length=200)
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='rt_profile')
    rw = models.ForeignKey(RW, on_delete=models.CASCADE, related_name='rts')
    area = models.CharField(max_length=255, null=True, blank=True)
    phone = models.CharField(max_length=20, null=True, blank=True)
    address = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'rt'
    
    def __str__(self):
        return f"RT: {self.name} (under {self.rw.name})"


class House(models.Model):
    rt = models.ForeignKey(RT, on_delete=models.PROTECT, related_name='houses')
    number = models.CharField(max_length=80)
    address = models.CharField(max_length=255, blank=True)
    owner_name = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['rt', 'number'], name='unique_house_number_per_rt')]
        ordering = ['number']

    def __str__(self):
        return self.number


class RTStaff(models.Model):
    rt = models.ForeignKey(RT, on_delete=models.PROTECT, related_name='staff')
    user = models.OneToOneField(User, on_delete=models.PROTECT, related_name='staff_profile')
    position = models.CharField(max_length=20, choices=[('bendahara', 'Bendahara'), ('sekretaris', 'Sekretaris'), ('penagih', 'Petugas penagihan')])
    created_at = models.DateTimeField(auto_now_add=True)


class CashAccount(models.Model):
    rt = models.ForeignKey(RT, on_delete=models.PROTECT, related_name='cash_accounts')
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=[('cash', 'Tunai'), ('bank', 'Bank')])
    opening_balance = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['rt', 'name'], name='unique_cash_account_per_rt'), models.CheckConstraint(check=models.Q(opening_balance__gte=0), name='cash_opening_nonnegative')]


class CashTransaction(models.Model):
    rt = models.ForeignKey(RT, on_delete=models.PROTECT, related_name='cash_transactions')
    account = models.ForeignKey(CashAccount, on_delete=models.PROTECT, related_name='transactions')
    idempotency_key = models.UUIDField()
    direction = models.CharField(max_length=3, choices=[('in', 'Pemasukan'), ('out', 'Pengeluaran')])
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    description = models.CharField(max_length=255)
    transaction_date = models.DateField()
    status = models.CharField(max_length=10, choices=[('pending', 'Menunggu'), ('posted', 'Dicatat'), ('rejected', 'Ditolak'), ('reversed', 'Dibatalkan')])
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='created_cash_transactions')
    approved_by = models.ForeignKey(User, on_delete=models.PROTECT, blank=True, null=True, related_name='approved_cash_transactions')
    approved_at = models.DateTimeField(blank=True, null=True)
    reversal_reason = models.CharField(max_length=255, blank=True)
    reversed_by = models.ForeignKey(User, on_delete=models.PROTECT, blank=True, null=True, related_name='reversed_cash_transactions')
    reversed_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        constraints = [models.UniqueConstraint(fields=['rt', 'idempotency_key'], name='unique_cash_transaction_key_per_rt'), models.CheckConstraint(check=models.Q(amount__gt=0), name='cash_transaction_positive')]


class Family(models.Model):
    rt = models.ForeignKey(RT, on_delete=models.PROTECT, related_name='families')
    house = models.ForeignKey(House, on_delete=models.PROTECT, related_name='families')
    number = models.CharField(max_length=16)
    head_name = models.CharField(max_length=200)
    occupancy = models.CharField(max_length=10, choices=[('owner', 'Pemilik'), ('tenant', 'Penyewa'), ('other', 'Lainnya')], default='owner')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['rt', 'number'], name='unique_family_number_per_rt')]
        ordering = ['head_name']

    def __str__(self):
        return self.head_name


class FeeType(models.Model):
    rt = models.ForeignKey(RT, on_delete=models.PROTECT, related_name='fee_types')
    name = models.CharField(max_length=120)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['rt', 'name'], name='unique_fee_name_per_rt'), models.CheckConstraint(check=models.Q(amount__gt=0), name='fee_amount_positive')]


class FeeInvoice(models.Model):
    rt = models.ForeignKey(RT, on_delete=models.PROTECT, related_name='fee_invoices')
    house = models.ForeignKey(House, on_delete=models.PROTECT, related_name='fee_invoices')
    fee_type = models.ForeignKey(FeeType, on_delete=models.PROTECT, related_name='invoices')
    period = models.DateField()
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['house', 'fee_type', 'period'], name='unique_house_fee_period'), models.CheckConstraint(check=models.Q(amount__gt=0), name='invoice_amount_positive')]
        ordering = ['-period', 'house__number']


class FeePayment(models.Model):
    rt = models.ForeignKey(RT, on_delete=models.PROTECT, related_name='fee_payments')
    house = models.ForeignKey(House, on_delete=models.PROTECT, related_name='fee_payments')
    idempotency_key = models.UUIDField()
    method = models.CharField(max_length=10, choices=[('cash', 'Tunai'), ('transfer', 'Transfer')])
    status = models.CharField(max_length=10, choices=[('pending', 'Menunggu'), ('confirmed', 'Diterima'), ('rejected', 'Ditolak'), ('reversed', 'Dibatalkan')])
    note = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='created_fee_payments')
    verified_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name='verified_fee_payments')
    created_at = models.DateTimeField(auto_now_add=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    reversal_reason = models.CharField(max_length=255, blank=True)
    reversed_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name='reversed_fee_payments')
    reversed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['rt', 'idempotency_key'], name='unique_fee_payment_key_per_rt')]
        ordering = ['-created_at']


class FeePaymentAllocation(models.Model):
    payment = models.ForeignKey(FeePayment, on_delete=models.PROTECT, related_name='allocations')
    invoice = models.ForeignKey(FeeInvoice, on_delete=models.PROTECT, related_name='allocations')
    amount = models.DecimalField(max_digits=14, decimal_places=2)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['payment', 'invoice'], name='unique_invoice_per_fee_payment'), models.CheckConstraint(check=models.Q(amount__gt=0), name='fee_allocation_positive')]


class TransactionAttachment(models.Model):
    rt = models.ForeignKey(RT, on_delete=models.PROTECT, related_name='transaction_attachments')
    fee_payment = models.ForeignKey(FeePayment, on_delete=models.PROTECT, null=True, blank=True, related_name='attachments')
    cash_transaction = models.ForeignKey(CashTransaction, on_delete=models.PROTECT, null=True, blank=True, related_name='attachments')
    filename = models.CharField(max_length=150)
    content_type = models.CharField(max_length=40)
    size = models.PositiveIntegerField()
    data = models.BinaryField(editable=False)
    uploaded_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='transaction_attachments')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']
        constraints = [models.CheckConstraint(check=(models.Q(fee_payment__isnull=False, cash_transaction__isnull=True) | models.Q(fee_payment__isnull=True, cash_transaction__isnull=False)), name='attachment_one_transaction')]


class Resident(models.Model):
    # Model data warga/resident, bisa link ke User atau stand-alone
    STATUS_CHOICES = [
        ('aktif', 'Aktif'),
        ('tidak aktif', 'Tidak Aktif'),
    ]
    
    name = models.CharField(max_length=200)
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(max_length=255, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='aktif')
    
    # Additional fields for resident information
    ktp = models.CharField(max_length=16, null=True, blank=True, verbose_name='Nomor KTP')
    kk = models.CharField(max_length=16, null=True, blank=True, verbose_name='Nomor Kartu Keluarga')
    jumlah_keluarga = models.IntegerField(null=True, blank=True, default=1, verbose_name='Jumlah Anggota Keluarga')
    kepala_keluarga = models.CharField(max_length=200, null=True, blank=True, verbose_name='Nama Kepala Keluarga')
    birth_place = models.CharField(max_length=120, blank=True)
    birth_date = models.DateField(null=True, blank=True)
    occupation = models.CharField(max_length=120, blank=True)
    marital_status = models.CharField(max_length=10, blank=True)
    religion = models.CharField(max_length=20, blank=True)
    gender = models.CharField(max_length=10, blank=True)
    house_status = models.CharField(max_length=15, blank=True)
    block_number = models.CharField(max_length=80, blank=True)
    kk_photo = models.BinaryField(null=True, blank=True, editable=False)
    kk_photo_type = models.CharField(max_length=40, blank=True)
    ktp_photo = models.BinaryField(null=True, blank=True, editable=False)
    ktp_photo_type = models.CharField(max_length=40, blank=True)
    
    user = models.OneToOneField(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='resident_profile')
    rt = models.ForeignKey(RT, on_delete=models.CASCADE, related_name='residents', null=True, blank=True)
    family = models.ForeignKey(Family, on_delete=models.PROTECT, null=True, blank=True, related_name='residents')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'residents'
        
    def __str__(self):
        return self.name


class LetterSequence(models.Model):
    rt = models.ForeignKey(RT, on_delete=models.PROTECT, related_name='letter_sequences')
    year = models.PositiveIntegerField()
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['rt', 'year'], name='unique_letter_sequence_per_rt_year')]


class ResidentMovement(models.Model):
    rt = models.ForeignKey(RT, on_delete=models.PROTECT, related_name='resident_movements')
    resident = models.ForeignKey(Resident, on_delete=models.PROTECT, related_name='movements')
    idempotency_key = models.UUIDField(unique=True)
    kind = models.CharField(max_length=10, choices=[('in', 'Masuk'), ('out', 'Keluar'), ('birth', 'Kelahiran'), ('death', 'Kematian')])
    effective_on = models.DateField()
    notes = models.CharField(max_length=255, blank=True)
    status_before = models.CharField(max_length=20)
    status_after = models.CharField(max_length=20)
    account_was_active = models.BooleanField(null=True, blank=True)
    account_version_after = models.PositiveIntegerField(null=True, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='created_resident_movements')
    created_at = models.DateTimeField(auto_now_add=True)
    reversed_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name='reversed_resident_movements')
    reversed_at = models.DateTimeField(null=True, blank=True)
    reversal_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ['-effective_on', '-created_at', '-id']


class ResidentAccountChange(models.Model):
    rt = models.ForeignKey(RT, on_delete=models.PROTECT, related_name='resident_account_changes')
    resident = models.ForeignKey(Resident, on_delete=models.PROTECT, related_name='account_changes')
    active = models.BooleanField()
    reason = models.CharField(max_length=255)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='resident_account_changes')
    created_at = models.DateTimeField(auto_now_add=True)


class ResidentRegistrationRequest(models.Model):
    rt = models.ForeignKey(RT, on_delete=models.PROTECT, related_name='registration_requests')
    name = models.CharField(max_length=200)
    email = models.EmailField(max_length=255)
    phone = models.CharField(max_length=20)
    address = models.TextField()
    ktp = models.CharField(max_length=16)
    kk = models.CharField(max_length=16)
    birth_place = models.CharField(max_length=120, blank=True)
    birth_date = models.DateField(null=True, blank=True)
    occupation = models.CharField(max_length=120, blank=True)
    marital_status = models.CharField(max_length=10, blank=True, choices=[('suami', 'Suami'), ('istri', 'Istri'), ('janda', 'Janda'), ('duda', 'Duda'), ('anak', 'Anak')])
    religion = models.CharField(max_length=20, blank=True)
    gender = models.CharField(max_length=10, blank=True, choices=[('male', 'Laki-laki'), ('female', 'Perempuan')])
    house_status = models.CharField(max_length=15, blank=True, choices=[('owner', 'Milik sendiri'), ('contract', 'Kontrak'), ('boarding', 'Kos'), ('other', 'Lainnya')])
    block_number = models.CharField(max_length=80, blank=True)
    kk_photo = models.BinaryField(null=True, blank=True, editable=False)
    kk_photo_type = models.CharField(max_length=40, blank=True)
    ktp_photo = models.BinaryField(null=True, blank=True, editable=False)
    ktp_photo_type = models.CharField(max_length=40, blank=True)
    password = models.CharField(max_length=255)
    status = models.CharField(max_length=10, choices=[('pending', 'Menunggu'), ('approved', 'Disetujui'), ('rejected', 'Ditolak')], default='pending')
    reviewed_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name='reviewed_registration_requests')
    reviewed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['rt', 'email'], name='unique_registration_email_per_rt')]
        ordering = ['-created_at', '-id']


class LetterRequest(models.Model):
    rt = models.ForeignKey(RT, on_delete=models.PROTECT, related_name='letter_requests')
    resident = models.ForeignKey(Resident, on_delete=models.PROTECT, related_name='letter_requests')
    requested_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='requested_letters')
    kind = models.CharField(max_length=20, choices=[('domicile', 'Domisili'), ('business', 'Usaha'), ('skck', 'SKCK'), ('other', 'Lainnya')])
    purpose = models.TextField(max_length=1000)
    status = models.CharField(max_length=10, choices=[('pending', 'Menunggu'), ('approved', 'Disetujui'), ('rejected', 'Ditolak')], default='pending')
    rejection_reason = models.CharField(max_length=255, blank=True)
    number = models.CharField(max_length=60, blank=True)
    applicant_name = models.CharField(max_length=200)
    applicant_nik = models.CharField(max_length=16, blank=True)
    applicant_address = models.TextField(blank=True)
    rt_name = models.CharField(max_length=200, blank=True)
    rt_area = models.CharField(max_length=255, blank=True)
    signer_name = models.CharField(max_length=200, blank=True)
    reviewed_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name='reviewed_letters')
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        constraints = [models.UniqueConstraint(fields=['rt', 'number'], condition=~models.Q(number=''), name='unique_letter_number_per_rt')]


class Asset(models.Model):
    rt = models.ForeignKey(RT, on_delete=models.PROTECT, related_name='assets')
    name = models.CharField(max_length=160)
    quantity = models.PositiveIntegerField(default=1)
    condition = models.CharField(max_length=10, choices=[('good', 'Baik'), ('repair', 'Perlu perbaikan'), ('damaged', 'Rusak')], default='good')
    notes = models.TextField(blank=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name', 'id']
        constraints = [models.UniqueConstraint(fields=['rt', 'name'], name='unique_asset_name_per_rt'), models.CheckConstraint(check=models.Q(quantity__gte=1), name='asset_quantity_positive')]


class AssetLoan(models.Model):
    idempotency_key = models.UUIDField(unique=True)
    asset = models.ForeignKey(Asset, on_delete=models.PROTECT, related_name='loans')
    resident = models.ForeignKey(Resident, on_delete=models.PROTECT, related_name='asset_loans')
    quantity = models.PositiveIntegerField()
    borrowed_on = models.DateField()
    due_on = models.DateField(null=True, blank=True)
    returned_on = models.DateField(null=True, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='created_asset_loans')
    returned_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name='returned_asset_loans')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        constraints = [models.CheckConstraint(check=models.Q(quantity__gte=1), name='asset_loan_quantity_positive')]


class AssetMaintenance(models.Model):
    asset = models.ForeignKey(Asset, on_delete=models.PROTECT, related_name='maintenance')
    description = models.CharField(max_length=255)
    performed_on = models.DateField()
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='asset_maintenance')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-performed_on', '-id']


class CommunityEvent(models.Model):
    rt = models.ForeignKey(RT, on_delete=models.PROTECT, related_name='community_events')
    title = models.CharField(max_length=160)
    kind = models.CharField(max_length=10, choices=[('work', 'Kerja bakti'), ('meeting', 'Rapat'), ('other', 'Lainnya')])
    scheduled_at = models.DateTimeField()
    location = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=[('scheduled', 'Dijadwalkan'), ('cancelled', 'Dibatalkan')], default='scheduled')
    cancellation_reason = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='created_community_events')
    cancelled_by = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True, related_name='cancelled_community_events')
    cancelled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['scheduled_at', 'id']


class Feedback(models.Model):
    # Model feedback/keluhan dari warga, bisa dikasih reply sama RT/RW
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='feedbacks', db_column='user_id')
    rt = models.ForeignKey(RT, on_delete=models.CASCADE, related_name='feedbacks')
    author = models.CharField(max_length=200)
    title = models.CharField(max_length=255)
    content = models.TextField()
    rating = models.IntegerField(null=True, blank=True)
    date = models.DateField(auto_now_add=True)
    reply = models.TextField(null=True, blank=True)
    replied_at = models.DateTimeField(null=True, blank=True)
    replied_by = models.CharField(max_length=200, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'feedbacks'
        
    def __str__(self):
        return self.title


class Announcement(models.Model):
    # Model pengumuman dari RT/RW ke warga, ada priority: high/medium/low
    PRIORITY_CHOICES = [
        ('high', 'High'),
        ('medium', 'Medium'),
        ('low', 'Low'),
    ]
    
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='announcements', db_column='user_id')
    rt = models.ForeignKey(RT, on_delete=models.CASCADE, related_name='announcements', null=True, blank=True)
    title = models.CharField(max_length=255)
    content = models.TextField()
    author = models.CharField(max_length=200)
    date = models.DateField(auto_now_add=True)
    priority = models.CharField(max_length=20, choices=PRIORITY_CHOICES, default='medium')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'announcements'
        
    def __str__(self):
        return self.title


class SecuritySchedule(models.Model):
    # Model jadwal jaga keamanan, support 3 tipe: daily/weekly/monthly
    SHIFT_CHOICES = [
        ('Pagi', 'Pagi'),
        ('Siang', 'Siang'),
        ('Malam', 'Malam'),
    ]
    
    STATUS_CHOICES = [
        ('aktif', 'Aktif'),
        ('tidak aktif', 'Tidak Aktif'),
    ]
    
    SCHEDULE_TYPE_CHOICES = [
        ('daily', 'Harian'),
        ('weekly', 'Mingguan'),
        ('monthly', 'Bulanan'),
    ]
    
    WEEKDAY_CHOICES = [
        (0, 'Senin'),
        (1, 'Selasa'),
        (2, 'Rabu'),
        (3, 'Kamis'),
        (4, 'Jumat'),
        (5, 'Sabtu'),
        (6, 'Minggu'),
    ]
    
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='security_schedules', db_column='user_id')
    rw = models.ForeignKey(RW, on_delete=models.CASCADE, related_name='security_schedules')
    personnel = models.ForeignKey('SecurityPersonnel', on_delete=models.SET_NULL, null=True, blank=True, related_name='schedules')
    name = models.CharField(max_length=200)
    shift = models.CharField(max_length=20, choices=SHIFT_CHOICES)
    schedule_type = models.CharField(max_length=20, choices=SCHEDULE_TYPE_CHOICES, default='daily')
    date = models.DateField(null=True, blank=True)  # For daily schedules
    start_date = models.DateField(null=True, blank=True)  # For weekly/monthly range start
    end_date = models.DateField(null=True, blank=True)  # For weekly/monthly range end
    weekday = models.IntegerField(choices=WEEKDAY_CHOICES, null=True, blank=True)  # For weekly (0-6)
    month_day = models.IntegerField(null=True, blank=True)  # For monthly (1-31)
    time = models.CharField(max_length=50)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='aktif')
    notes = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'security_schedules'
        
    def __str__(self):
        if self.schedule_type == 'weekly':
            return f'{self.name} - {self.shift} (Mingguan)'
        elif self.schedule_type == 'monthly':
            return f'{self.name} - {self.shift} (Bulanan)'
        return f'{self.name} - {self.shift} ({self.date})'


class SecurityPersonnel(models.Model):
    """Master data untuk petugas keamanan"""
    # Model master data petugas keamanan, bisa di-link ke jadwal
    STATUS_CHOICES = [
        ('aktif', 'Aktif'),
        ('tidak aktif', 'Tidak Aktif'),
    ]
    
    rw = models.ForeignKey(RW, on_delete=models.CASCADE, related_name='security_personnel')
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=20)
    email = models.EmailField(max_length=255, null=True, blank=True)
    address = models.TextField(null=True, blank=True)
    area = models.CharField(max_length=255, null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='aktif')
    notes = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        db_table = 'security_personnel'
        
    def __str__(self):
        return f'{self.name} ({self.rw.name})'
