from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('core', '0018_resident_movements')]
    operations = [
        migrations.AlterField(model_name='resident', name='address', field=models.TextField(blank=True)),
        migrations.AlterField(model_name='resident', name='phone', field=models.CharField(blank=True, max_length=20)),
        migrations.AlterField(model_name='resident', name='email', field=models.EmailField(blank=True, max_length=255)),
    ]
