from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("mailimport", "0012_trusted_imap_delivery")]

    operations = [
        migrations.AddField(
            model_name="contactreplayjob",
            name="policy_revision",
            field=models.UUIDField(editable=False, null=True),
        ),
        migrations.CreateModel(
            name="MailboxImportPolicy",
            fields=[
                ("slot", models.PositiveSmallIntegerField(
                    choices=[(1, "IMAP-Eingang A"), (2, "IMAP-Eingang B")], primary_key=True, serialize=False,
                )),
                ("approved_source_id", models.CharField(blank=True, max_length=64, null=True)),
                ("revision", models.UUIDField(editable=False, null=True)),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(condition=models.Q(slot__in=(1, 2)), name="mailimport_two_import_policies"),
                ],
            },
        ),
    ]
