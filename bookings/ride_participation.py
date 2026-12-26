"""Invitations, replies and consent-based contact sharing for a ride proposal."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from secrets import token_hex

from django.conf import settings
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.db.models.functions import Lower, Trim
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.debug import sensitive_variables

from mailimport.email_address import normalize_contact_email
from mailimport import outbound
from mailimport.participant_settings import get_functional_addresses

from .models import (
    DEFAULT_RIDE_LEAD_DAYS,
    BookingStatus,
    RideCase,
    RideConfiguration,
    RideMailDelivery,
    RideNotice,
    RideParticipation,
    RideReplyEvent,
)
from .ride_codes import code_digest, compact_code_v1, display_code, group_short_code, legacy_code, normalize_code
from .ride_plan import ride_inquiry_plan, unattempted_invitation
from .ride_segments import ride_segments
from .ride_texts import render_ride_mail, ride_texts
from .rides_matching import BERLIN, ride_scope
from .services import _lock_import
from .visibility import visible_seat_condition


CONTACT_CHANNELS = (("email", "E-Mail"), ("whatsapp", "WhatsApp"), ("call", "Anruf"))
_CHANNEL_LABELS = dict(CONTACT_CHANNELS)
_PHONE_CHANNELS = {"whatsapp", "call"}
_TEST_PHONE = re.compile(r"000(?:[ -]?[0-9]){3,12}")
_PHONE = re.compile(r"\+?[0-9][0-9 ()/.-]*[0-9]")
_POSSIBLY_DELIVERED = (RideMailDelivery.Status.SENT, RideMailDelivery.Status.UNCERTAIN)
_ISSUED_DELIVERY_STATUSES = (RideMailDelivery.Status.SENDING, *_POSSIBLY_DELIVERED)


class RideInquiryPilotRestricted(ValueError):
    """The participant group is outside the pilot recipient list."""


def portal_enabled():
    return settings.HTTPS and bool(settings.RIDE_PORTAL_HOST)


def _test_email(email):
    return email.rpartition("@")[2].casefold().endswith(".invalid")


def invite_code(participation):
    return display_code(participation)


@dataclass(frozen=True)
class _RidePeriod:
    starts_at: datetime
    ends_at: datetime
    legacy_whole_course: bool = False


def _matching_ride_period(seat, case, *, allow_legacy=False):
    if seat.is_test != case.is_test or seat.status != BookingStatus.CONFIRMED or seat.participant is None:
        return None
    session = seat.session
    if settings.BMS_PRODUCTION and session.is_test:
        return None
    email = normalize_contact_email(seat.participant.email)
    if not email or _test_email(email) != case.is_test or session.is_online or session.school != case.school:
        return None
    for segment in ride_segments(session):
        if segment.departure_day == case.travel_date and segment.return_day == case.return_date:
            return _RidePeriod(segment.starts_at, segment.ends_at)

    if (
        allow_legacy
        and session.starts_at.astimezone(BERLIN).date() == case.travel_date
        and session.ends_at.astimezone(BERLIN).date() == case.return_date
    ):
        return _RidePeriod(session.starts_at, session.ends_at, legacy_whole_course=True)
    return None


def _period_expiry(ends_at):
    return ends_at.astimezone(UTC) + timedelta(days=1)


def _open_ride_case(case):
    return (
        case.removed_at is None and case.direction == RideCase.ROUND_TRIP
        and case.status != RideCase.Status.CLOSED
        and not (settings.BMS_PRODUCTION and case.is_test)
    )


def with_case_membership(queryset):
    seat_links = RideCase.seats.through.objects.filter(
        ridecase_id=OuterRef("case_id"), courseseat_id=OuterRef("seat_id"),
    )
    issued_invitations = RideNotice.objects.filter(
        Q(participation__case__is_test=True)
        | Q(deliveries__status__in=_POSSIBLY_DELIVERED),
        participation_id=OuterRef("pk"), kind=RideNotice.Kind.INVITATION,
    )
    return queryset.annotate(is_case_member=Exists(seat_links), invitation_issued=Exists(issued_invitations))


def visible_ride_participation_condition(prefix="", *, include_retired=False) -> Q:
    current = Q() if include_retired else Q(**{f"{prefix}retired_at__isnull": True})
    if not settings.BMS_PRODUCTION:
        return current
    # A retained regular invitation can outlive a deleted booking.
    visible_booking = visible_seat_condition(f"{prefix}seat__") | Q(**{f"{prefix}seat__isnull": True})
    return current & visible_booking & ~Q(**{f"{prefix}session__is_test": True})


def _entries():
    entries = RideParticipation.objects.filter(visible_ride_participation_condition()).select_related(
        "case", "participant", "seat__participant", "seat__session__course",
    )
    if settings.BMS_PRODUCTION:
        entries = entries.filter(case__is_test=False)
    return with_case_membership(entries)


def ride_access_request_candidates(email):
    return _entries().alias(recipient=Lower(Trim("email"))).filter(
        recipient=email, case__is_test=False, expires_at__gt=timezone.now(), invitation_issued=True,
    )


def _accessible_ride_period(entry, now, *, functional_addresses=None):
    if not (
        entry.seat_id is not None
        and entry.expires_at > now
        and entry.seat.participant_id == entry.participant_id
        and entry.seat.session_id == entry.session_id
        and entry.email == entry.participant.email
    ):
        return None
    if not entry.case.is_test:
        excluded = get_functional_addresses() if functional_addresses is None else functional_addresses
        if normalize_contact_email(entry.email) in excluded:
            return None
    period = _matching_ride_period(entry.seat, entry.case, allow_legacy=entry.is_case_member)
    if period is None or now >= _period_expiry(period.ends_at):
        return None
    if now >= period.starts_at:
        # A started seat can drop from the future match while its own participation still applies.
        return period
    if period.legacy_whole_course:
        return period if entry.invitation_issued else None
    if not (entry.case.currently_matches and entry.is_case_member):
        return None
    return period


def _has_access(entry, now, *, functional_addresses=None):
    return _accessible_ride_period(entry, now, functional_addresses=functional_addresses) is not None


def _check_access(entry):
    if entry and _open_ride_case(entry.case) and _has_access(entry, timezone.now()):
        return entry
    return None


@sensitive_variables("code")
def participation_for_code(code):
    """Look up an eligible, unused code without consuming it."""
    return _ride_code_candidate(code, now=timezone.now())[0]


@sensitive_variables("code", "digest")
def _ride_code_candidate(code, *, now):
    code = normalize_code(code)
    if not portal_enabled() or code is None:
        return None, None
    digest = code_digest(code)
    if len(code) == 16:
        delivery = RideMailDelivery.objects.filter(access_code_digest=digest).values_list(
            "pk", "notice__participation_id", "status", "access_code_expires_at", "access_code_redeemed_at",
        ).first()
        if delivery is not None:
            delivery_id, participation_id, status, expires, redeemed = delivery
            if redeemed is not None or expires is None or expires <= now or status not in _ISSUED_DELIVERY_STATUSES:
                return None, None
            return _check_access(_entries().filter(pk=participation_id).first()), delivery_id
    field = "short_token_digest" if len(code) == 16 else "token_digest"
    entry = _entries().filter(**{field: digest}, legacy_code_redeemed_at__isnull=True).first()
    return _check_access(entry), None


@sensitive_variables("code", "entry")
def redeem_ride_code(code):
    entry, delivery_id = _ride_code_candidate(code, now=timezone.now())
    if entry is None:
        return None
    now = timezone.now()
    if delivery_id is not None:
        redeemed = RideMailDelivery.objects.filter(
            pk=delivery_id, access_code_digest=code_digest(normalize_code(code)), access_code_redeemed_at__isnull=True,
            access_code_expires_at__gt=now, status__in=_ISSUED_DELIVERY_STATUSES,
        ).update(access_code_redeemed_at=now)
    else:
        # The two formats of a legacy invitation must share a single use.
        redeemed = RideParticipation.objects.filter(
            pk=entry.pk, legacy_code_redeemed_at__isnull=True, expires_at__gt=now,
        ).update(legacy_code_redeemed_at=now)
    return entry if redeemed else None


def active_participation(participation_id, token_digest):
    if not portal_enabled():
        return None
    return _check_access(_entries().filter(pk=participation_id, token_digest=token_digest).first())


@transaction.atomic
def set_ride_automation(enabled):
    _lock_import()
    RideConfiguration.objects.update_or_create(pk=1, defaults={"automatic_inquiries": enabled})


def uninvited_participants():
    invitations = RideParticipation.objects.filter(
        case_id=OuterRef("ridecase_id"), participant_id=OuterRef("courseseat__participant_id"), retired_at__isnull=True,
    ).exclude(unattempted_invitation())
    return Exists(RideCase.seats.through.objects.filter(
        visible_seat_condition("courseseat__"), ridecase_id=OuterRef("pk"), courseseat__participant_id__isnull=False,
    ).filter(~Exists(invitations)))


def _create_notices(case, notices):
    if not notices:
        return
    created = RideNotice.objects.bulk_create(notices)
    if not case.is_test:
        from .ride_mail import queue_ride_notices

        queue_ride_notices(created)


@transaction.atomic
def start_ride_inquiry(case_id, *, automatic=False, now=None, expected_fingerprint=None):
    if not portal_enabled():
        raise ValueError("Der Zugang zum Teilnahmeportal ist noch nicht eingerichtet.")
    _lock_import()
    now = now or timezone.now()
    case = RideCase.objects.select_for_update().filter(ride_scope(), pk=case_id).first()
    if case is None or not _open_ride_case(case) or not case.currently_matches or case.earliest <= now:
        raise ValueError("Für diesen Vorschlag ist derzeit keine Abfrage möglich.")
    if not case.is_test and not (outbound.outbound_automation_enabled() if automatic else outbound.outbound_enabled()):
        raise ValueError("Echte Teilnahmeabfragen sind für diese Startart nicht freigegeben.")
    config = RideConfiguration.objects.filter(pk=1).first()
    automation_on = bool(config and config.automatic_inquiries)
    if automation_on != automatic:
        raise ValueError("Die Einstellung für den Abfragestart wurde geändert.")
    if automatic:
        lead_days = config.lead_days if config else DEFAULT_RIDE_LEAD_DAYS
        if case.travel_date > timezone.localdate(now, timezone=BERLIN) + timedelta(days=lead_days):
            return 0
    plan = ride_inquiry_plan(case, now=now)
    if expected_fingerprint is not None and not constant_time_compare(plan.fingerprint, expected_fingerprint):
        raise ValueError("Die Auswahl hat sich geändert. Prüfe die Vorschau erneut.")
    if plan.pilot_restricted:
        raise RideInquiryPilotRestricted(plan.blocked_reason)
    if plan.blocked_reason:
        raise ValueError(plan.blocked_reason)
    entries, retries = [], []
    for row in plan.rows:
        if not row.eligible:
            continue
        if row.retry_notice_id:
            retries.append(RideMailDelivery(notice_id=row.retry_notice_id))
            continue
        seat, ends_at = row.seat, row.ends_at
        entry = RideParticipation(
            case=case, seat=seat, session=seat.session, participant=seat.participant,
            email=seat.participant.email, expires_at=_period_expiry(ends_at),
        )
        if case.is_test:
            entry.token_digest = code_digest(legacy_code(entry.token_seed))
            entry.short_token_digest = code_digest(compact_code_v1(entry.token_seed))
        else:
            # The stable digest is only a session verifier for new live participations.
            entry.token_digest = token_hex(32)
        entries.append(entry)
    RideParticipation.objects.bulk_create(entries)
    _create_notices(case, [
        RideNotice(participation=entry, kind=RideNotice.Kind.INVITATION) for entry in entries
    ])
    RideMailDelivery.objects.bulk_create(retries)
    return len(entries) + len(retries)


def run_automatic_ride_inquiries(*, now=None):
    if not portal_enabled():
        return 0
    lead_days = RideConfiguration.objects.filter(pk=1, automatic_inquiries=True).values_list(
        "lead_days", flat=True,
    ).first()
    if lead_days is None:
        return 0
    live_automation = outbound.outbound_automation_enabled()
    if settings.BMS_PRODUCTION and not live_automation:
        return 0
    now = now or timezone.now()
    cases = RideCase.objects.filter(
        ride_scope(),
        direction=RideCase.ROUND_TRIP, currently_matches=True, earliest__gt=now,
        travel_date__lte=timezone.localdate(now, timezone=BERLIN) + timedelta(days=lead_days),
        removed_at__isnull=True,
    ).exclude(status=RideCase.Status.CLOSED).filter(uninvited_participants())
    if not live_automation:
        cases = cases.filter(is_test=True)
    started = 0
    for case_id in cases.values_list("pk", flat=True):
        try:
            started += start_ride_inquiry(case_id, automatic=True, now=now)
        except ValueError:
            # The case or the setting can change between selection and lock acquisition.
            continue
    return started


def _consenting_entries(case, *, now=None):
    if not _open_ride_case(case):
        return {}
    now = now or timezone.now()
    excluded = () if case.is_test else get_functional_addresses()
    return {
        entry.pk: entry
        for entry in _entries().filter(
            case=case, answer=RideParticipation.Answer.YES, consented_at__isnull=False,
        ).order_by("participant__name", "pk")
        if _has_access(entry, now, functional_addresses=excluded)
    }


def expire_booking_participation(seat_id, *, cancelled=False):
    """Retire access under the import lock, before changing the seat.

    Cancellation ends the entire participation. A later reconfirmation can
    start a new one without carrying over the previous consent or codes.
    """
    now = timezone.now()
    entries = _entries().filter(seat_id=seat_id)
    if cancelled:
        entries = entries.filter(case__return_latest__gt=now)
    else:
        entries = entries.filter(expires_at__gt=now)
    for entry in entries:
        before = _consenting_entries(entry.case)
        entry.expires_at = min(entry.expires_at, now)
        fields = ["expires_at"]
        if cancelled:
            entry.retired_at = now
            entry.consented_at = None
            entry.phone = entry.brigade = ""
            entry.channels = []
            fields += ["retired_at", "consented_at", "phone", "brigade", "channels"]
            RideMailDelivery.objects.filter(
                notice__participation=entry, status=RideMailDelivery.Status.PENDING,
            ).update(status=RideMailDelivery.Status.CANCELLED, finished_at=now)
        entry.save(update_fields=fields)
        if entry.pk in before and len(before) >= 2:
            _create_notices(entry.case, [
                RideNotice(participation_id=entry_id, kind=RideNotice.Kind.WITHDRAWAL)
                for entry_id in before if entry_id != entry.pk
            ])


def _call_number(entry):
    """Offer a dial action only for real numbers explicitly shared for calls."""
    if entry.case.is_test or "call" not in entry.channels or not _PHONE.fullmatch(entry.phone):
        return ""
    return re.sub(r"[ ()/.-]", "", entry.phone)


def current_portal_entries(case, *, now, masked=False):
    """Use the same booking, date and membership checks for both read-only views."""
    entries = _entries().filter(case_id=case.pk, expires_at__gt=now).defer(
        "token_seed", "token_digest", "short_token_digest",
    ).order_by("participant__name", "pk")
    if masked:
        entries = entries.defer("phone", "brigade", "legacy_code_redeemed_at")
    excluded = () if case.is_test else get_functional_addresses()
    return {
        entry.pk: entry for entry in entries
        if _open_ride_case(entry.case) and _has_access(entry, now, functional_addresses=excluded)
    }


def portal_peers(current, participation_id):
    """Only participants with mutual consent can see each other."""
    own = current.get(participation_id)
    if own is None:
        return 0, []
    available = [
        entry for entry in current.values()
        if entry.pk != own.pk and entry.answer != RideParticipation.Answer.NO
    ]
    if own.answer != RideParticipation.Answer.YES or not own.consented_at:
        return len(available), []
    return len(available), [
        entry for entry in available if entry.answer == RideParticipation.Answer.YES and entry.consented_at
    ]


def shared_contact(entry):
    """Only the values shared by a consenting peer returned by portal_peers."""
    return {
        "name": entry.participant.name,
        "brigade": entry.brigade,
        "email": entry.email if "email" in entry.channels else "",
        "phone": entry.phone if _PHONE_CHANNELS.intersection(entry.channels) else "",
        "phone_channels": [_CHANNEL_LABELS[channel] for channel in entry.channels if channel in _PHONE_CHANNELS],
    }


def portal_overview(participation):
    current = current_portal_entries(participation.case, now=timezone.now())
    possible_peer_count, peers = portal_peers(current, participation.pk)
    contacts = [{**shared_contact(entry), "call_number": _call_number(entry)} for entry in peers]
    return possible_peer_count, contacts


def validate_ride_phone(phone, *, is_test):
    if is_test:
        if not _TEST_PHONE.fullmatch(phone):
            raise ValueError("Verwende eine Testnummer wie 000 000 001.")
    elif not _PHONE.fullmatch(phone) or not 6 <= sum(char.isascii() and char.isdigit() for char in phone) <= 15:
        raise ValueError("Gib eine gültige Telefonnummer mit Vorwahl ein.")


def _reply_data(answer, brigade, phone, channels, consent, *, is_test):
    if answer == RideParticipation.Answer.NO:
        return "", "", []
    if answer != RideParticipation.Answer.YES or not consent:
        raise ValueError("Bestätige deine Auswahl und die Kontaktfreigabe.")
    selected = set(channels)
    if not selected or selected - _CHANNEL_LABELS.keys():
        raise ValueError("Wähle mindestens einen gültigen Kontaktweg.")
    brigade, phone = brigade.strip(), phone.strip()
    if len(brigade) > 120:
        raise ValueError("Die Feuerwehr darf höchstens 120 Zeichen lang sein.")
    if _PHONE_CHANNELS.intersection(selected):
        if len(phone) > 25:
            raise ValueError("Die Telefonnummer darf höchstens 25 Zeichen lang sein.")
        validate_ride_phone(phone, is_test=is_test)
    else:
        phone = ""
    return brigade, phone, [channel for channel, _ in CONTACT_CHANNELS if channel in selected]


@transaction.atomic
def record_ride_reply(participation_id, token_digest, *, answer, brigade="", phone="", channels=(), consent=False):
    _lock_import()
    entry = active_participation(participation_id, token_digest)
    if entry is None:
        raise ValueError("Dieser Zugang ist nicht mehr gültig.")
    case = RideCase.objects.select_for_update().get(pk=entry.case_id)
    if not _open_ride_case(case):
        raise ValueError("Dieser Zugang ist nicht mehr gültig.")
    brigade, phone, channels = _reply_data(answer, brigade, phone, channels, consent, is_test=case.is_test)
    if (entry.answer, entry.brigade, entry.phone, entry.channels) == (answer, brigade, phone, channels):
        return entry

    before = _consenting_entries(case)
    now = timezone.now()
    if entry.answer != answer:
        if entry.answer != RideParticipation.Answer.PENDING and entry.answered_at:
            RideReplyEvent.objects.create(participation=entry, answer=entry.answer, answered_at=entry.answered_at)
        entry.answered_at = now
    entry.answer, entry.brigade, entry.phone, entry.channels = answer, brigade, phone, channels
    entry.consented_at = now if answer == RideParticipation.Answer.YES else None
    entry.save(update_fields=["answer", "brigade", "phone", "channels", "answered_at", "consented_at"])
    after = _consenting_entries(case)
    shared_before = set(before) if len(before) >= 2 else set()
    shared_after = set(after) if len(after) >= 2 else set()
    newly_sharing = shared_after - shared_before
    notices = [
        RideNotice(participation_id=entry_id, kind=RideNotice.Kind.CONTACTS)
        for entry_id in sorted(newly_sharing)
    ]
    if newly_sharing:
        notices.extend(
            RideNotice(participation_id=entry_id, kind=RideNotice.Kind.NEW_PEER)
            for entry_id in sorted(shared_before & shared_after)
        )
    if entry.pk in shared_before and answer == RideParticipation.Answer.NO:
        notices.extend(
            RideNotice(participation_id=entry_id, kind=RideNotice.Kind.WITHDRAWAL)
            for entry_id in sorted(shared_before - {entry.pk})
        )
    _create_notices(case, notices)
    return entry


@sensitive_variables()
def notice_preview(notice, *, access_code=None, code_expires_at=None):
    participation = notice.participation
    case = participation.case
    school = case.get_school_display()
    start = case.travel_date.strftime("%d.%m.%Y")
    period = start if case.return_date == case.travel_date else f"{start} bis {case.return_date:%d.%m.%Y}"
    course = participation.session.course.name if participation.session else "Lehrgang"
    code = group_short_code(access_code) if access_code else invite_code(participation)
    portal = f"https://{settings.RIDE_PORTAL_HOST}{reverse('ride_portal')}"
    return render_ride_mail(
        ride_texts(notice.kind), name=participation.participant.name, course=course,
        school=school, period=period, portal=portal, code=code, is_test=case.is_test,
        code_expires_at=code_expires_at,
    ) | {"recipient": participation.email}


@sensitive_variables()
def ride_notice_can_deliver(notice, *, now):
    entry = notice.participation
    if not hasattr(entry, "is_case_member"):
        entry = _entries().filter(pk=entry.pk).first()
        if entry is None:
            return False
        notice.participation = entry
    case = entry.case
    if case.is_test or not portal_enabled() or not _open_ride_case(case):
        return False
    period = _accessible_ride_period(entry, now)
    if period is None:
        return False
    if notice.kind == RideNotice.Kind.ACCESS:
        return entry.invitation_issued
    if notice.kind == RideNotice.Kind.REMINDER:
        from .ride_reminders import reminder_still_due

        return not period.legacy_whole_course and reminder_still_due(entry, now)
    if notice.kind == RideNotice.Kind.INVITATION:
        if (period.legacy_whole_course or now >= min(case.earliest, period.starts_at)) and not any(
            delivery.status == RideMailDelivery.Status.SENT
            or (delivery.status == RideMailDelivery.Status.UNCERTAIN
                and (delivery.access_code_digest or entry.legacy_code_redeemed_at))
            for delivery in notice.deliveries.all()
        ):
            return False
    else:
        consenting = _consenting_entries(case, now=now)
        if entry.pk not in consenting:
            return False
        if notice.kind != RideNotice.Kind.CONTACTS:
            latest = next((item for item in reversed(list(entry.notices.all()))
                           if item.kind not in (RideNotice.Kind.INVITATION, RideNotice.Kind.ACCESS, RideNotice.Kind.REMINDER)), None)
            if latest is None or latest.pk != notice.pk:
                return False
        if notice.kind != RideNotice.Kind.WITHDRAWAL and len(consenting) < 2:
            return False
    return True
