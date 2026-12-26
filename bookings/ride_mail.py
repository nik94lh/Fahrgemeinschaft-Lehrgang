"""Queue and deliver live ride notices without replaying interrupted SMTP attempts."""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q, Window
from django.db.models.functions import Lag, Lower, Trim
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from mailimport import outbound
from mailimport.email_address import normalize_contact_email
from mailimport.models import MailApproval

from .models import RideMailDelivery, RideNotice
from .ride_codes import code_digest, mail_code_lifetime, new_access_code
from .ride_participation import notice_preview, ride_access_request_candidates, ride_notice_can_deliver
from .ride_plan import ride_inquiry_plan
from .services import _lock_import
from .system_status import _mailbox_lines, _worker_status


Status = RideMailDelivery.Status
ACTIVE_DELIVERIES = {Status.PENDING, Status.SENDING}
CLAIM_TIMEOUT = timedelta(minutes=15)
ACCESS_REQUEST_INTERVAL = timedelta(minutes=5)
ACCESS_REQUEST_HOURLY_LIMIT = 3
ACCESS_REQUEST_DAILY_LIMIT = 6
INVITATION_KINDS = (RideNotice.Kind.INVITATION, RideNotice.Kind.REMINDER)


def invitations_waiting_for_import():
    """Summarize outstanding approvals and the latest active inbox checks without polling IMAP."""
    if MailApproval.objects.filter(status=MailApproval.Status.QUEUED).exists():
        return True
    return any(line.state not in {"ok", "off"} for line in _mailbox_lines(*_worker_status(timezone.now())))


@transaction.atomic
def queue_ride_notices(notices):
    """Prepare first attempts for newly created live notices while outbound mail is enabled."""
    notice_ids = {notice.pk for notice in notices}
    if not notice_ids or not outbound.outbound_enabled():
        return 0
    _lock_import()
    candidates = RideNotice.objects.filter(
        pk__in=notice_ids, participation__case__is_test=False, deliveries__isnull=True,
    ).values_list("pk", flat=True)
    return len(RideMailDelivery.objects.bulk_create([RideMailDelivery(notice_id=pk) for pk in candidates]))


def can_resend_ride_notice(notice, *, now=None):
    if notice.kind == RideNotice.Kind.REMINDER or not outbound.outbound_enabled():
        return False
    pilot = outbound.pilot_ride_recipients()
    if pilot is not None and normalize_contact_email(notice.participation.email) not in pilot:
        return False
    latest = next(iter(notice.deliveries.all()), None)
    return (
        (latest is None or latest.status not in ACTIVE_DELIVERIES)
        and ride_notice_can_deliver(notice, now=now or timezone.now())
    )


@transaction.atomic
def queue_ride_resend(notice_id):
    _lock_import()
    notice = RideNotice.objects.filter(pk=notice_id).first()
    if notice is None or not can_resend_ride_notice(notice):
        raise ValueError("Für diese Nachricht kann derzeit kein Versand eingeplant werden.")
    return RideMailDelivery.objects.create(notice=notice)


@sensitive_variables("email")
def _access_request_limited(email, now):
    # One request queues one delivery per eligible ride. Keep only the newest
    # timestamp in each group, even when dispatch crosses a minute boundary.
    recent = list(
        RideMailDelivery.objects.alias(recipient=Lower(Trim("notice__participation__email")))
        .filter(notice__kind=RideNotice.Kind.ACCESS, recipient=email, created_at__gt=now - timedelta(days=1))
        .alias(newer=Window(Lag("created_at"), order_by=("-created_at", "-pk")))
        .filter(Q(newer__isnull=True) | Q(created_at__lt=F("newer") - ACCESS_REQUEST_INTERVAL))
        .order_by("-created_at", "-pk")
        .values_list("created_at", flat=True)[:ACCESS_REQUEST_DAILY_LIMIT]
    )
    return (
        len(recent) >= ACCESS_REQUEST_DAILY_LIMIT
        or sum(stamp > now - timedelta(hours=1) for stamp in recent) >= ACCESS_REQUEST_HOURLY_LIMIT
        or any(stamp >= now - ACCESS_REQUEST_INTERVAL for stamp in recent)
    )


@sensitive_variables("email", "entries", "entry")
@transaction.atomic
def queue_ride_access_request(email):
    email = normalize_contact_email(email)
    if not email or not outbound.outbound_enabled():
        return
    pilot = outbound.pilot_ride_recipients()
    if pilot is not None and email not in pilot:
        return

    entries = ride_access_request_candidates(email)
    if not entries.exists():
        return
    _lock_import()
    now = timezone.now()
    if _access_request_limited(email, now):
        return

    for entry in entries:
        candidate = RideNotice(participation=entry, kind=RideNotice.Kind.ACCESS)
        if not ride_notice_can_deliver(candidate, now=now):
            continue
        notice, _ = RideNotice.objects.get_or_create(participation=entry, kind=RideNotice.Kind.ACCESS)
        if not notice.deliveries.filter(status__in=ACTIVE_DELIVERIES).exists():
            RideMailDelivery.objects.create(notice=notice)


@sensitive_variables("code")
@transaction.atomic(durable=True)
def _claim_delivery(delivery_id):
    pending = RideMailDelivery.objects.filter(pk=delivery_id, status=Status.PENDING)
    validity = pending.values_list("notice__kind", "notice__participation__expires_at").first()
    if validity is None:
        return None
    kind, participation_expires_at = validity
    code = new_access_code()
    now = timezone.now()
    claimed = pending.update(
        status=Status.SENDING, claimed_at=now,
        access_code_digest=code_digest(code),
        access_code_expires_at=min(now + mail_code_lifetime(kind), participation_expires_at),
    )
    # Commit the digest with the claim so a mail accepted just before a worker stops can still be used.
    return code if claimed else None


def _release_claim(delivery):
    delivery.status = Status.PENDING
    delivery.claimed_at = None
    delivery.access_code_digest = None
    delivery.access_code_expires_at = None
    delivery.save(update_fields=["status", "claimed_at", "access_code_digest", "access_code_expires_at"])


def _notice_still_valid(notice, now):
    if not ride_notice_can_deliver(notice, now=now):
        return False
    entry = notice.participation
    if notice.kind not in INVITATION_KINDS or now >= entry.case.earliest:
        # After departure only a replacement for an already issued invitation
        # can get here. Existing access does not depend on a future match.
        return True
    # Recompute the same selection as the preview. Neither a stale case membership
    # nor a new review on the *other* booking should result in an invitation.
    plan = ride_inquiry_plan(entry.case, now=now)
    available = {row.seat.pk: row.seat.participant_id for row in plan.rows if row.available}
    return (
        available.get(entry.seat_id) == entry.participant_id
        and any(peer != entry.participant_id for peer in available.values())
    )


@sensitive_variables("code", "payload")
@transaction.atomic
def _send_claimed_delivery(delivery_id, code):
    delivery = RideMailDelivery.objects.select_for_update().filter(pk=delivery_id, status=Status.SENDING).first()
    if delivery is None:
        return False
    if not outbound.outbound_enabled():
        _release_claim(delivery)
        return False

    notice = delivery.notice
    if notice.kind in INVITATION_KINDS and invitations_waiting_for_import():
        # An operator may have approved a new batch since this cycle's poll.
        _release_claim(delivery)
        return False

    if not _notice_still_valid(notice, timezone.now()):
        delivery.status = Status.CANCELLED
    else:
        payload = notice_preview(notice, access_code=code, code_expires_at=delivery.access_code_expires_at)
        try:
            outbound.send_ride_mail(
                recipient=payload["recipient"], subject=payload["subject"], body=payload["body"],
                message_id=f"<bms-ride-{delivery.pk}@{settings.RIDE_PORTAL_HOST}>",
            )
        except outbound.SMTPDeliveryUncertain:
            delivery.status = Status.UNCERTAIN
        except outbound.SMTPReleaseBlocked:
            _release_claim(delivery)
            return False
        except outbound.SMTPDeliveryError:
            delivery.status = Status.FAILED
        else:
            delivery.status = Status.SENT
    delivery.finished_at = timezone.now()
    delivery.save(update_fields=["status", "finished_at"])
    if delivery.status == Status.SENT:
        RideMailDelivery.objects.filter(
            notice_id=delivery.notice_id, access_code_expires_at__gt=delivery.finished_at,
            access_code_redeemed_at__isnull=True,
        ).exclude(pk=delivery.pk).update(access_code_expires_at=delivery.finished_at)
    return delivery.status == Status.SENT


@sensitive_variables("code")
def deliver_ride_mail(*, limit=25, defer_invitations=False):
    """Process a batch of pending attempts and return the number accepted by SMTP."""
    if not outbound.outbound_enabled():
        return 0
    now = timezone.now()
    RideMailDelivery.objects.filter(status=Status.SENDING, claimed_at__lte=now - CLAIM_TIMEOUT).update(
        status=Status.UNCERTAIN, finished_at=now,
    )
    pending = RideMailDelivery.objects.filter(status=Status.PENDING)
    if defer_invitations or invitations_waiting_for_import():
        pending = pending.exclude(notice__kind__in=INVITATION_KINDS)
    pilot = outbound.pilot_ride_recipients()
    if pilot is not None:
        pending = pending.alias(recipient=Lower(Trim("notice__participation__email"))).filter(recipient__in=pilot)
    pending_ids = list(pending.order_by("pk").values_list("pk", flat=True)[:limit])
    sent = 0
    for pk in pending_ids:
        if code := _claim_delivery(pk):
            sent += _send_claimed_delivery(pk, code)
    return sent
