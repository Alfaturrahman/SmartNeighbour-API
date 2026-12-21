from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('core', '0011_user_auth_version')]
    operations = [
        migrations.AlterField(model_name='user', name='role', field=models.CharField(choices=[('rw', 'Rukun Warga'), ('rt', 'Rukun Tetangga'), ('staff', 'Pengurus RT'), ('warga', 'Warga/Resident')], max_length=20)),
        migrations.CreateModel(name='RTStaff', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('position', models.CharField(choices=[('bendahara', 'Bendahara')], max_length=20)), ('created_at', models.DateTimeField(auto_now_add=True)),
            ('rt', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='staff', to='core.rt')),
            ('user', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name='staff_profile', to='core.user')),
        ]),
        migrations.CreateModel(name='CashAccount', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('name', models.CharField(max_length=120)), ('kind', models.CharField(choices=[('cash', 'Tunai'), ('bank', 'Bank')], max_length=10)),
            ('opening_balance', models.DecimalField(decimal_places=2, default=0, max_digits=14)), ('created_at', models.DateTimeField(auto_now_add=True)),
            ('rt', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='cash_accounts', to='core.rt')),
        ]),
        migrations.CreateModel(name='CashTransaction', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('idempotency_key', models.UUIDField()), ('direction', models.CharField(choices=[('in', 'Pemasukan'), ('out', 'Pengeluaran')], max_length=3)),
            ('amount', models.DecimalField(decimal_places=2, max_digits=14)), ('description', models.CharField(max_length=255)), ('transaction_date', models.DateField()),
            ('status', models.CharField(choices=[('pending', 'Menunggu'), ('posted', 'Dicatat'), ('rejected', 'Ditolak'), ('reversed', 'Dibatalkan')], max_length=10)),
            ('approved_at', models.DateTimeField(blank=True, null=True)), ('reversal_reason', models.CharField(blank=True, max_length=255)), ('reversed_at', models.DateTimeField(blank=True, null=True)), ('created_at', models.DateTimeField(auto_now_add=True)),
            ('account', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='transactions', to='core.cashaccount')),
            ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='created_cash_transactions', to='core.user')),
            ('approved_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='approved_cash_transactions', to='core.user')),
            ('reversed_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='reversed_cash_transactions', to='core.user')),
            ('rt', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='cash_transactions', to='core.rt')),
        ], options={'ordering': ['-created_at', '-id']}),
        migrations.AddConstraint(model_name='cashaccount', constraint=models.UniqueConstraint(fields=('rt', 'name'), name='unique_cash_account_per_rt')),
        migrations.AddConstraint(model_name='cashaccount', constraint=models.CheckConstraint(check=models.Q(('opening_balance__gte', 0)), name='cash_opening_nonnegative')),
        migrations.AddConstraint(model_name='cashtransaction', constraint=models.UniqueConstraint(fields=('rt', 'idempotency_key'), name='unique_cash_transaction_key_per_rt')),
        migrations.AddConstraint(model_name='cashtransaction', constraint=models.CheckConstraint(check=models.Q(('amount__gt', 0)), name='cash_transaction_positive')),
    ]
