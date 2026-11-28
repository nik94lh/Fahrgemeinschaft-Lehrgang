from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("mailimport", "0010_outbound_mail_configuration")]

    operations = [
        migrations.AddField(
            model_name="outboundmailconfiguration",
            name="release_mode",
            field=models.CharField(
                blank=True, choices=[("off", "Aus"), ("pilot", "Pilotversand"), ("regular", "Regulärer Versand")],
                db_default="", default="", max_length=7,
            ),
        ),
        migrations.AddField(
            model_name="outboundmailconfiguration",
            name="pilot_recipient_addresses",
            field=models.TextField(blank=True, db_default="", default=""),
        ),
    ]
