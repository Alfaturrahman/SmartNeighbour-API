from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('core', '0017_transaction_attachments')]
    operations = [migrations.CreateModel(name='ResidentMovement', fields=[
        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
        ('idempotency_key', models.UUIDField(unique=True)),
        ('kind', models.CharField(choices=[('in', 'Masuk'), ('out', 'Keluar'), ('birth', 'Kelahiran'), ('death', 'Kematian')], max_length=10)),
        ('effective_on', models.DateField()), ('notes', models.CharField(blank=True, max_length=255)),
        ('status_before', models.CharField(max_length=20)), ('status_after', models.CharField(max_length=20)), ('account_was_active', models.BooleanField(blank=True, null=True)), ('account_version_after', models.PositiveIntegerField(blank=True, null=True)),
        ('created_at', models.DateTimeField(auto_now_add=True)), ('reversed_at', models.DateTimeField(blank=True, null=True)), ('reversal_reason', models.CharField(blank=True, max_length=255)),
        ('rt', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='resident_movements', to='core.rt')),
        ('resident', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='movements', to='core.resident')),
        ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='created_resident_movements', to='core.user')),
        ('reversed_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='reversed_resident_movements', to='core.user')),
    ], options={'ordering': ['-effective_on', '-created_at', '-id']}), migrations.CreateModel(name='ResidentAccountChange', fields=[
        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
        ('active', models.BooleanField()), ('reason', models.CharField(max_length=255)), ('created_at', models.DateTimeField(auto_now_add=True)),
        ('rt', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='resident_account_changes', to='core.rt')),
        ('resident', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='account_changes', to='core.resident')),
        ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='resident_account_changes', to='core.user')),
    ])]
