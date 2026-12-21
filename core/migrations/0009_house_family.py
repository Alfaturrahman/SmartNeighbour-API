from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('core', '0008_feedback_rating_optional')]

    operations = [
        migrations.CreateModel(
            name='House',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('number', models.CharField(max_length=80)),
                ('address', models.CharField(blank=True, max_length=255)),
                ('owner_name', models.CharField(blank=True, max_length=200)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('rt', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='houses', to='core.rt')),
            ],
            options={'ordering': ['number']},
        ),
        migrations.CreateModel(
            name='Family',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('number', models.CharField(max_length=16)),
                ('head_name', models.CharField(max_length=200)),
                ('occupancy', models.CharField(choices=[('owner', 'Pemilik'), ('tenant', 'Penyewa'), ('other', 'Lainnya')], default='owner', max_length=10)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('house', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='families', to='core.house')),
                ('rt', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='families', to='core.rt')),
            ],
            options={'ordering': ['head_name']},
        ),
        migrations.AddField(
            model_name='resident', name='family',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='residents', to='core.family'),
        ),
        migrations.AddConstraint(model_name='house', constraint=models.UniqueConstraint(fields=('rt', 'number'), name='unique_house_number_per_rt')),
        migrations.AddConstraint(model_name='family', constraint=models.UniqueConstraint(fields=('rt', 'number'), name='unique_family_number_per_rt')),
    ]
