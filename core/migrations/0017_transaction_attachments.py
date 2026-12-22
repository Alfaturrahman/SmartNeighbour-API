from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('core', '0016_community_events')]
    operations = [
        migrations.CreateModel(name='TransactionAttachment', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('filename', models.CharField(max_length=150)), ('content_type', models.CharField(max_length=40)),
            ('size', models.PositiveIntegerField()), ('data', models.BinaryField(editable=False)), ('created_at', models.DateTimeField(auto_now_add=True)),
            ('rt', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='transaction_attachments', to='core.rt')),
            ('fee_payment', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='attachments', to='core.feepayment')),
            ('cash_transaction', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='attachments', to='core.cashtransaction')),
            ('uploaded_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='transaction_attachments', to='core.user')),
        ], options={'ordering': ['created_at', 'id']}),
        migrations.AddConstraint(model_name='transactionattachment', constraint=models.CheckConstraint(check=(models.Q(fee_payment__isnull=False, cash_transaction__isnull=True) | models.Q(fee_payment__isnull=True, cash_transaction__isnull=False)), name='attachment_one_transaction')),
    ]
