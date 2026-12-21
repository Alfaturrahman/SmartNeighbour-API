from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('core', '0014_staff_positions')]
    operations = [
        migrations.CreateModel(name='Asset', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('name', models.CharField(max_length=160)), ('quantity', models.PositiveIntegerField(default=1)),
            ('condition', models.CharField(choices=[('good', 'Baik'), ('repair', 'Perlu perbaikan'), ('damaged', 'Rusak')], default='good', max_length=10)),
            ('notes', models.TextField(blank=True)), ('active', models.BooleanField(default=True)), ('created_at', models.DateTimeField(auto_now_add=True)),
            ('rt', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='assets', to='core.rt')),
        ], options={'ordering': ['name', 'id']}),
        migrations.CreateModel(name='AssetLoan', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')), ('idempotency_key', models.UUIDField(unique=True)),
            ('quantity', models.PositiveIntegerField()), ('borrowed_on', models.DateField()), ('due_on', models.DateField(blank=True, null=True)), ('returned_on', models.DateField(blank=True, null=True)), ('created_at', models.DateTimeField(auto_now_add=True)),
            ('asset', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='loans', to='core.asset')),
            ('resident', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='asset_loans', to='core.resident')),
            ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='created_asset_loans', to='core.user')),
            ('returned_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='returned_asset_loans', to='core.user')),
        ], options={'ordering': ['-created_at', '-id']}),
        migrations.CreateModel(name='AssetMaintenance', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('description', models.CharField(max_length=255)), ('performed_on', models.DateField()), ('created_at', models.DateTimeField(auto_now_add=True)),
            ('asset', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='maintenance', to='core.asset')),
            ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='asset_maintenance', to='core.user')),
        ], options={'ordering': ['-performed_on', '-id']}),
        migrations.AddConstraint(model_name='asset', constraint=models.UniqueConstraint(fields=('rt', 'name'), name='unique_asset_name_per_rt')),
        migrations.AddConstraint(model_name='asset', constraint=models.CheckConstraint(check=models.Q(('quantity__gte', 1)), name='asset_quantity_positive')),
        migrations.AddConstraint(model_name='assetloan', constraint=models.CheckConstraint(check=models.Q(('quantity__gte', 1)), name='asset_loan_quantity_positive')),
    ]
