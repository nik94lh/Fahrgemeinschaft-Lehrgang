from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from ...models import AdminMFA
from ...sessions import revoke_account_sessions


class Command(BaseCommand):
    help = "Verwirft den zweiten Faktor eines Administratorkontos und verlangt eine Neueinrichtung."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--confirm", action="store_true")

    @transaction.atomic
    def handle(self, *, username, confirm, **options):
        if not confirm:
            raise CommandError("Bestätige den Vorgang mit --confirm. Alle vorhandenen Sitzungen dieses Kontos werden widerrufen.")
        user = get_user_model().objects.select_for_update().filter(username=username, is_active=True, is_superuser=True).first()
        if user is None:
            raise CommandError("Aktives Administratorkonto nicht gefunden.")
        AdminMFA.objects.update_or_create(user=user, defaults={"secret_encrypted": "", "last_step": None})
        revoke_account_sessions(user)
        self.stdout.write("Zweiter Faktor zurückgesetzt. Bei der nächsten Anmeldung ist eine Neueinrichtung erforderlich.")
