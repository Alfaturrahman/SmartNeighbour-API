from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('core', '0009_house_family')]

    operations = [
        migrations.CreateModel(name='FeeType', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('name', models.CharField(max_length=120)), ('amount', models.DecimalField(decimal_places=2, max_digits=14)),
            ('active', models.BooleanField(default=True)), ('created_at', models.DateTimeField(auto_now_add=True)),
            ('rt', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='fee_types', to='core.rt')),
        ]),
        migrations.CreateModel(name='FeeInvoice', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('period', models.DateField()), ('amount', models.DecimalField(decimal_places=2, max_digits=14)), ('created_at', models.DateTimeField(auto_now_add=True)),
            ('fee_type', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='invoices', to='core.feetype')),
            ('house', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='fee_invoices', to='core.house')),
            ('rt', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='fee_invoices', to='core.rt')),
        ], options={'ordering': ['-period', 'house__number']}),
        migrations.CreateModel(name='FeePayment', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('idempotency_key', models.UUIDField()), ('method', models.CharField(choices=[('cash', 'Tunai'), ('transfer', 'Transfer')], max_length=10)),
            ('status', models.CharField(choices=[('pending', 'Menunggu'), ('confirmed', 'Diterima'), ('rejected', 'Ditolak'), ('reversed', 'Dibatalkan')], max_length=10)),
            ('note', models.CharField(blank=True, max_length=255)), ('created_at', models.DateTimeField(auto_now_add=True)), ('verified_at', models.DateTimeField(blank=True, null=True)), ('reversal_reason', models.CharField(blank=True, max_length=255)), ('reversed_at', models.DateTimeField(blank=True, null=True)),
            ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='created_fee_payments', to='core.user')),
            ('house', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='fee_payments', to='core.house')),
            ('rt', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='fee_payments', to='core.rt')),
            ('verified_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='verified_fee_payments', to='core.user')),
            ('reversed_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='reversed_fee_payments', to='core.user')),
        ], options={'ordering': ['-created_at']}),
        migrations.CreateModel(name='FeePaymentAllocation', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('amount', models.DecimalField(decimal_places=2, max_digits=14)),
            ('invoice', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='allocations', to='core.feeinvoice')),
            ('payment', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='allocations', to='core.feepayment')),
        ]),
        migrations.AddConstraint(model_name='feetype', constraint=models.UniqueConstraint(fields=('rt', 'name'), name='unique_fee_name_per_rt')),
        migrations.AddConstraint(model_name='feetype', constraint=models.CheckConstraint(check=models.Q(('amount__gt', 0)), name='fee_amount_positive')),
        migrations.AddConstraint(model_name='feeinvoice', constraint=models.UniqueConstraint(fields=('house', 'fee_type', 'period'), name='unique_house_fee_period')),
        migrations.AddConstraint(model_name='feeinvoice', constraint=models.CheckConstraint(check=models.Q(('amount__gt', 0)), name='invoice_amount_positive')),
        migrations.AddConstraint(model_name='feepayment', constraint=models.UniqueConstraint(fields=('rt', 'idempotency_key'), name='unique_fee_payment_key_per_rt')),
        migrations.AddConstraint(model_name='feepaymentallocation', constraint=models.UniqueConstraint(fields=('payment', 'invoice'), name='unique_invoice_per_fee_payment')),
        migrations.AddConstraint(model_name='feepaymentallocation', constraint=models.CheckConstraint(check=models.Q(('amount__gt', 0)), name='fee_allocation_positive')),
    ]
