from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('core', '0012_staff_cash')]
    operations = [
        migrations.CreateModel(name='LetterSequence', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('year', models.PositiveIntegerField()), ('last_number', models.PositiveIntegerField(default=0)),
            ('rt', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='letter_sequences', to='core.rt')),
        ]),
        migrations.CreateModel(name='LetterRequest', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('kind', models.CharField(choices=[('domicile', 'Domisili'), ('business', 'Usaha'), ('skck', 'SKCK'), ('other', 'Lainnya')], max_length=20)),
            ('purpose', models.TextField(max_length=1000)),
            ('status', models.CharField(choices=[('pending', 'Menunggu'), ('approved', 'Disetujui'), ('rejected', 'Ditolak')], default='pending', max_length=10)),
            ('rejection_reason', models.CharField(blank=True, max_length=255)), ('number', models.CharField(blank=True, max_length=60)),
            ('applicant_name', models.CharField(max_length=200)), ('applicant_nik', models.CharField(blank=True, max_length=16)), ('applicant_address', models.TextField(blank=True)),
            ('rt_name', models.CharField(blank=True, max_length=200)), ('rt_area', models.CharField(blank=True, max_length=255)), ('signer_name', models.CharField(blank=True, max_length=200)),
            ('reviewed_at', models.DateTimeField(blank=True, null=True)), ('created_at', models.DateTimeField(auto_now_add=True)),
            ('resident', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='letter_requests', to='core.resident')),
            ('requested_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='requested_letters', to='core.user')),
            ('reviewed_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='reviewed_letters', to='core.user')),
            ('rt', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='letter_requests', to='core.rt')),
        ], options={'ordering': ['-created_at', '-id']}),
        migrations.AddConstraint(model_name='lettersequence', constraint=models.UniqueConstraint(fields=('rt', 'year'), name='unique_letter_sequence_per_rt_year')),
        migrations.AddConstraint(model_name='letterrequest', constraint=models.UniqueConstraint(condition=~models.Q(number=''), fields=('rt', 'number'), name='unique_letter_number_per_rt')),
    ]
