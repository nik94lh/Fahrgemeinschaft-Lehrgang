from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("mailimport", "0011_outbound_release_mode")]

    operations = [
        migrations.AddField(
            model_name="mailboxcursor",
            name="last_unverified",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="mailreceipt",
            name="trusted_delivery",
            field=models.BooleanField(db_default=False, default=False),
        ),
        migrations.AlterField(
            model_name="mailreceipt",
            name="outcome",
            field=models.CharField(
                choices=[
                    ("applied", "Verarbeitet"), ("review", "Klärung nötig"), ("duplicate", "Bereits verarbeitet"),
                    ("address_added", "Adresse ergänzt"), ("skipped", "Übersprungen"), ("unverified", "Herkunft ungeprüft"),
                ],
                max_length=16,
            ),
        ),
    ]
