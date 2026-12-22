from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('core', '0019_resident_optional_contact')]
    operations = [migrations.CreateModel(name='ResidentRegistrationRequest', fields=[
        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
        ('name', models.CharField(max_length=200)), ('email', models.EmailField(max_length=255)),
        ('phone', models.CharField(max_length=20)), ('address', models.TextField()),
        ('ktp', models.CharField(max_length=16)), ('kk', models.CharField(blank=True, max_length=16)),
        ('password', models.CharField(max_length=255)),
        ('status', models.CharField(choices=[('pending', 'Menunggu'), ('approved', 'Disetujui'), ('rejected', 'Ditolak')], default='pending', max_length=10)),
        ('reviewed_at', models.DateTimeField(blank=True, null=True)), ('rejection_reason', models.CharField(blank=True, max_length=255)),
        ('created_at', models.DateTimeField(auto_now_add=True)),
        ('reviewed_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='reviewed_registration_requests', to='core.user')),
        ('rt', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='registration_requests', to='core.rt')),
    ], options={'ordering': ['-created_at', '-id']}), migrations.AddConstraint(model_name='residentregistrationrequest', constraint=models.UniqueConstraint(fields=('rt', 'email'), name='unique_registration_email_per_rt'))]
