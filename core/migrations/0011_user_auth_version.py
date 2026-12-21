from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('core', '0010_fee_billing')]
    operations = [migrations.AddField(model_name='user', name='auth_version', field=models.PositiveIntegerField(default=0))]
