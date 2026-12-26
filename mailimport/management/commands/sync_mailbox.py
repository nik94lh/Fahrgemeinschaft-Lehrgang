from time import sleep

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError
from django.utils import timezone

from bookings.ride_mail import deliver_ride_mail, invitations_waiting_for_import
from bookings.ride_participation import run_automatic_ride_inquiries
from bookings.ride_reminders import queue_due_reminders
from bookings.rides_matching import sync_ride_cases

from mailimport.contact_replay import process_contact_replay
from mailimport.imap_sync import (
    DEFAULT_BATCH_SIZE,
    MAX_BATCH_SIZE,
    ImapSyncError,
    load_configuration,
    sync_mailbox,
)
from mailimport.mail_approval import process_mail_approvals
from mailimport.models import MailboxConfiguration, WorkerStatus


class Command(BaseCommand):
    help = "Ruft neue E-Mails aus den freigegebenen Postfächern ausschließlich lesend ab."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=DEFAULT_BATCH_SIZE, help="Nachrichten pro Postfach und Abruf")
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--watch", action="store_true", help="Vordergrundprozess für wiederholten Abruf")
        mode.add_argument("--show-source-ids", action="store_true", help="Kennungen der aktiven Eingänge ohne Abruf anzeigen")
        parser.add_argument("--interval", type=int, default=120, help="Wartezeit in Sekunden zwischen Abrufen")

    def handle(self, *args, **options):
        limit, interval, watch = options["limit"], options["interval"], options["watch"]
        if not 1 <= limit <= MAX_BATCH_SIZE or interval < 1:
            raise CommandError("Abruflimit muss zwischen 1 und 100 liegen, Wartezeit mindestens 1 Sekunde.")

        try:
            while True:
                failed_slots, import_pending = self._poll(limit, watch, show_source_ids=options["show_source_ids"])
                if not watch:
                    return
                issues = [f"imap:{slot.value}" for slot in failed_slots]
                try:
                    process_mail_approvals()
                except DatabaseError:
                    issues.append("approval")
                    self.stderr.write("Die ausgewählten Mail-Eingänge konnten gerade nicht ausgewertet werden.")
                try:
                    process_contact_replay()
                except DatabaseError:
                    issues.append("contacts")
                    self.stderr.write("Der Adressabgleich konnte nicht fortgesetzt werden.")
                try:
                    sync_ride_cases()
                except DatabaseError:
                    issues.append("matching")
                    self.stderr.write("Der Abgleich der Fahrgemeinschaften ist fehlgeschlagen.")
                # A later message in this import can cancel an otherwise valid match.
                # Keep the queue intact until all inputs and the match refresh succeeded.
                if not import_pending and not issues:
                    try:
                        import_pending = invitations_waiting_for_import()
                        if not import_pending:
                            run_automatic_ride_inquiries()
                            queue_due_reminders()
                    except DatabaseError:
                        issues.append("inquiries")
                        self.stderr.write("Die Einladungen und Erinnerungen konnten nicht vorbereitet werden.")
                try:
                    if import_pending or issues:
                        deliver_ride_mail(defer_invitations=True)
                    else:
                        deliver_ride_mail()
                except DatabaseError:
                    issues.append("smtp")
                    self.stderr.write("Die Warteschlange für Fahrgemeinschaftsmails konnte nicht verarbeitet werden.")
                except Exception:
                    issues.append("smtp")
                    self.stderr.write("Der Versand von Fahrgemeinschaftsmails wurde wegen eines unerwarteten Fehlers unterbrochen.")
                try:
                    WorkerStatus.objects.update_or_create(pk=1, defaults={
                        "last_cycle_at": timezone.now(), "interval_seconds": interval, "issues": issues,
                    })
                except DatabaseError:
                    self.stderr.write("Der Stand des Hintergrunddienstes konnte nicht gespeichert werden.")
                sleep(interval)
        except KeyboardInterrupt:
            return

    def _poll(self, limit, watch, *, show_source_ids):
        import_pending = False
        sources = set()
        errors = {}
        for slot in MailboxConfiguration.Slot:
            try:
                config = load_configuration(slot)
                if config is None:
                    continue
                if config.source_id in sources:
                    raise ImapSyncError("Dieses Postfach ist beim anderen Eingang bereits aktiv.")
                sources.add(config.source_id)
                if show_source_ids:
                    self.stdout.write(f"{slot.label}: {config.source_id}")
                    continue
                result = sync_mailbox(config, limit=limit)
            except ImapSyncError as error:
                errors[slot] = f"{slot.label}: {error}"
            except Exception:
                errors[slot] = f"{slot.label}: Der IMAP-Abruf wurde wegen eines unerwarteten Fehlers abgebrochen."
            else:
                if result.has_more:
                    import_pending = True
                if not watch or result.processed or result.skipped or result.unverified or result.has_more:
                    self.stdout.write(
                        f"{slot.label}: Gelesen: {result.processed}. Übersprungen: {result.skipped}. "
                        f"Herkunft ungeprüft: {result.unverified}."
                    )

        if watch:
            for message in errors.values():
                self.stderr.write(message)
            return list(errors), import_pending
        if errors:
            raise CommandError("\n".join(errors.values()))
        elif not sources:
            self.stdout.write("Der IMAP-Abruf ist deaktiviert.")
        return [], import_pending
