"""Fill a missing participant address from a previously applied message."""

from enum import StrEnum

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.views.decorators.debug import sensitive_variables

from mailimport.email_address import normalize_contact_email
from mailimport.parser import MailParseError, ParsedMail, parse_eml
from mailimport.participant_settings import get_functional_addresses

from .models import CourseSeat, EmailEvent, Participant
from .services import (
    ACTIVATION_EVENTS,
    ACTIVE_STATUSES,
    _IdentityConflict,
    _has_other_bookings,
    _lock_import,
    _matches,
    _parsed_review_reason,
    _participant_with_email,
)


class ContactReplayResult(StrEnum):
    ADDED = "Die fehlende Adresse wurde ergänzt. Der Buchungsstatus blieb gleich."
    UNVERIFIED_SOURCE = "Für diesen Eingang ist keine geprüfte Herkunft beim Import belegt."
    UNREADABLE = "Die Mail war nicht verfügbar, zu groß oder nicht lesbar."
    UNSUPPORTED = "Die Mail ist keine unterstützte Genehmigung oder Teilnahmebestätigung."
    NO_ADDRESS = "Die Mail enthält keine eindeutig passende persönliche Teilnehmeradresse."
    ADDRESS_REVIEW = "Im ursprünglichen An-Feld steht eine Adresse zur Bestätigung."
    AMBIGUOUS_ADDRESS = "Im ursprünglichen An-Feld kommen mehrere Adressen für die Person in Frage."
    INVALID = "Die Nachricht enthält keine eindeutigen Angaben für einen Adressnachtrag."
    NO_APPLIED_EVENT = "Zur früheren Mail gibt es keine anwendbare Buchungszuordnung."
    NO_ACTIVE_BOOKING = "Die frühere Mail ist keiner aktiven Buchung mit Teilnehmer zugeordnet."
    BOOKING_CHANGED = "Die erkannten Angaben passen nicht mehr zur aktuell zugeordneten Buchung."
    SAME_ADDRESS = "Die erkannte Adresse ist bei diesem Teilnehmer bereits hinterlegt."
    OTHER_ADDRESS = "Beim Teilnehmer ist bereits eine andere Adresse hinterlegt."
    OPEN_REVIEW = "Zu dieser Buchung gibt es einen offenen Klärungsfall."
    PARTICIPANT_CHANGED = "Aus der Buchungshistorie lässt sich die ursprünglich zugeordnete Person nicht mehr eindeutig bestätigen."
    ADDRESS_IN_USE = "Die erkannte Adresse ist bereits in einem anderen Teilnehmerprofil hinterlegt."
    SHARED_PROFILE = "Das leere Teilnehmerprofil gehört zu mehreren Buchungen. Prüfe die Adresse für diese einzelne Buchung."
    PROFILE_CHANGED = "Das Teilnehmerprofil wurde während des Abgleichs geändert."


@sensitive_variables()
def enrich_contact_from_imported_mail(raw: bytes) -> bool:
    """Update only a provably unchanged blank contact."""
    return contact_replay_outcome(raw) == ContactReplayResult.ADDED


@sensitive_variables()
def contact_replay_outcome(raw: bytes, *, imported_event_id: int | None = None) -> ContactReplayResult:
    return check_contact_replay(raw, imported_event_id=imported_event_id)[0]


@sensitive_variables()
def check_contact_replay(
    raw: bytes, *, imported_event_id: int | None = None,
) -> tuple[ContactReplayResult, str | None, str]:
    """Read the EML in memory and return the reason for the update or skip."""
    try:
        mail = parse_eml(raw, functional_addresses=get_functional_addresses())
    except MailParseError as error:
        return ContactReplayResult.UNREADABLE, None, str(error)
    outcome = fill_existing_contact(mail, imported_event_id=imported_event_id)
    candidate = mail.participant_email_candidate if outcome == ContactReplayResult.ADDRESS_REVIEW else None
    detail = outcome.value
    if mail.address_note and outcome in (ContactReplayResult.NO_ADDRESS, ContactReplayResult.AMBIGUOUS_ADDRESS):
        detail = mail.address_note
    return outcome, candidate, detail


def _history_matches(event, seat) -> bool:
    history = seat.history
    sourced = list(history.filter(source_event=event)[:2])
    current_id = seat.participant_id
    if sourced:
        if len(sourced) != 1 or sourced[0].participant_id != current_id:
            return False
        original = sourced[0]
        later = history.filter(
            Q(recorded_at__gt=original.recorded_at)
            | Q(recorded_at=original.recorded_at, pk__gt=original.pk)
        )
        return not later.exclude(participant_id=current_id, previous_participant_id=current_id).exists()

    # A same-status import has no own history row. Use its earlier recorded occupant
    # only if the seat has no evidence of any other occupant.
    original = history.filter(recorded_at__lte=event.imported_at).order_by("-recorded_at", "-pk").first()
    if original is None or original.participant_id != current_id:
        return False
    unchanged = Q(participant_id=current_id) & (
        Q(previous_participant_id=current_id) | Q(previous_participant_id__isnull=True)
    )
    return not history.exclude(unchanged).exists()


@sensitive_variables()
@transaction.atomic
def fill_existing_contact(mail: ParsedMail, *, imported_event_id: int | None = None) -> ContactReplayResult:
    if mail.event_type not in ACTIVATION_EVENTS:
        return ContactReplayResult.UNSUPPORTED
    if mail.participant_email_ambiguous:
        return ContactReplayResult.AMBIGUOUS_ADDRESS
    email = mail.participant_email or mail.participant_email_candidate
    if not email:
        return ContactReplayResult.NO_ADDRESS
    if _parsed_review_reason(mail, mail.event_type, allow_partial=bool(mail.booking_reference)):
        return ContactReplayResult.INVALID
    _lock_import()
    # The caller supplies a recorded event only for the same mailbox, UIDVALIDITY and UID.
    source = {"sha256": mail.fingerprint} if imported_event_id is None else {"pk": imported_event_id}
    event = EmailEvent.objects.select_for_update().filter(
        state=EmailEvent.State.APPLIED, kind=mail.event_type, seat__isnull=False, **source,
    ).first()
    if event is None:
        return ContactReplayResult.NO_APPLIED_EVENT
    seat = CourseSeat.objects.select_for_update().filter(
        pk=event.seat_id, status__in=ACTIVE_STATUSES, participant__isnull=False, is_test=False,
    ).first()
    if seat is None:
        return ContactReplayResult.NO_ACTIVE_BOOKING
    if mail.booking_reference and seat.external_reference != mail.booking_reference:
        return ContactReplayResult.BOOKING_CHANGED
    if not _matches(seat, mail, allow_partial=bool(mail.booking_reference)):
        return ContactReplayResult.BOOKING_CHANGED

    if seat.participant.email:
        if normalize_contact_email(seat.participant.email) == email:
            return ContactReplayResult.SAME_ADDRESS
        return ContactReplayResult.OTHER_ADDRESS
    if seat.email_events.filter(state=EmailEvent.State.NEEDS_REVIEW).exists():
        return ContactReplayResult.OPEN_REVIEW
    if not _history_matches(event, seat):
        return ContactReplayResult.PARTICIPANT_CHANGED
    if not mail.participant_email:
        return ContactReplayResult.ADDRESS_REVIEW
    try:
        if _participant_with_email(mail.participant_name, email) is not None:
            return ContactReplayResult.ADDRESS_IN_USE
    except _IdentityConflict:
        return ContactReplayResult.ADDRESS_IN_USE
    if _has_other_bookings(seat):
        return ContactReplayResult.SHARED_PROFILE

    try:
        with transaction.atomic():
            updated = Participant.objects.filter(
                pk=seat.participant_id, email="", name=seat.participant.name,
            ).update(email=email)
    except IntegrityError:
        # The database unique index also protects writers outside the import lock.
        return ContactReplayResult.ADDRESS_IN_USE
    return ContactReplayResult.ADDED if updated else ContactReplayResult.PROFILE_CHANGED
