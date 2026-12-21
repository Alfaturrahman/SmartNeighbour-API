from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('core', '0013_letters')]
    operations = [migrations.AlterField(model_name='rtstaff', name='position', field=models.CharField(choices=[('bendahara', 'Bendahara'), ('sekretaris', 'Sekretaris'), ('penagih', 'Petugas penagihan')], max_length=20))]
