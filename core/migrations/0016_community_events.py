from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('core', '0015_inventory')]
    operations = [migrations.CreateModel(name='CommunityEvent', fields=[
        ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
        ('title', models.CharField(max_length=160)), ('kind', models.CharField(choices=[('work', 'Kerja bakti'), ('meeting', 'Rapat'), ('other', 'Lainnya')], max_length=10)),
        ('scheduled_at', models.DateTimeField()), ('location', models.CharField(max_length=255)), ('description', models.TextField(blank=True)),
        ('status', models.CharField(choices=[('scheduled', 'Dijadwalkan'), ('cancelled', 'Dibatalkan')], default='scheduled', max_length=10)),
        ('cancellation_reason', models.CharField(blank=True, max_length=255)), ('cancelled_at', models.DateTimeField(blank=True, null=True)), ('created_at', models.DateTimeField(auto_now_add=True)),
        ('rt', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='community_events', to='core.rt')),
        ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='created_community_events', to='core.user')),
        ('cancelled_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='cancelled_community_events', to='core.user')),
    ], options={'ordering': ['scheduled_at', 'id']})]
