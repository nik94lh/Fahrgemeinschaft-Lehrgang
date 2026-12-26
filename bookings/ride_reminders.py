"""One automatic follow-up per unanswered invitation and ride period."""

from datetime import timedelta

from django.db import transaction
from django.db.models import Exists, OuterRef, Subquery
from django.utils import timezone

from mailimport import outbound

from .models import RideCase, RideConfiguration, RideMailDelivery, RideNotice, RideParticipation
from .ride_participation import _matching_ride_period, current_portal_entries, portal_enabled
from .services import _lock_import


def _cutoff(now):
    if not portal_enabled():
        return None
    days = RideConfiguration.objects.filter(
        pk=1, reminders_enabled=True, automatic_inquiries=True,
    ).values_list("reminder_after_days", flat=True).first()
    if not days or not outbound.outbound_automation_enabled():
        return None
    return now - timedelta(days=days)


def _due(cutoff, now):
    # A manual resend restarts the delay. Never guess whether an uncertain attempt arrived.
    latest = RideMailDelivery.objects.filter(
        notice__participation_id=OuterRef("pk"), notice__kind=RideNotice.Kind.INVITATION,
    ).order_by("-created_at", "-pk")
    return RideParticipation.objects.filter(
        answer=RideParticipation.Answer.PENDING, expires_at__gt=now,
        case__is_test=False, case__currently_matches=True, case__removed_at__isnull=True,
        case__direction=RideCase.ROUND_TRIP, case__earliest__gt=now,
    ).exclude(case__status=RideCase.Status.CLOSED).alias(
        last_status=Subquery(latest.values("status")[:1]),
        last_sent=Subquery(latest.values("finished_at")[:1]),
    ).filter(last_status=RideMailDelivery.Status.SENT, last_sent__lte=cutoff)


def _unreminded(cutoff, now):
    # CANCELLED is set before SMTP. All other attempts, including uncertain
    # deliveries, must block another reminder even if the switch is toggled.
    attempted = RideMailDelivery.objects.filter(
        notice__kind=RideNotice.Kind.REMINDER, notice__participation_id=OuterRef("pk"),
    ).exclude(status=RideMailDelivery.Status.CANCELLED)
    return _due(cutoff, now).filter(~Exists(attempted))


def _possible_recipients(case, now):
    current = current_portal_entries(case, now=now, masked=True)
    available = [
        entry for entry in current.values()
        if entry.invitation_issued and entry.answer != RideParticipation.Answer.NO
        and (period := _matching_ride_period(entry.seat, case)) and period.starts_at > now
    ]
    if len(available) < 2:
        return set()
    return {entry.pk for entry in available if entry.answer == RideParticipation.Answer.PENDING}


def reminder_still_due(entry, now):
    cutoff = _cutoff(now)
    return (
        cutoff is not None
        and _due(cutoff, now).filter(pk=entry.pk).exists()
        and entry.pk in _possible_recipients(entry.case, now)
    )


@transaction.atomic
def _queue_for_case(case_id, now):
    _lock_import()
    cutoff = _cutoff(now)
    if cutoff is None:
        return 0
    due = _unreminded(cutoff, now).filter(case_id=case_id)
    ids = set(due.values_list("pk", flat=True))
    if not ids:
        return 0
    recipients = ids & _possible_recipients(RideCase.objects.get(pk=case_id), now)
    if not recipients:
        return 0
    notices = list(RideNotice.objects.filter(participation_id__in=recipients, kind=RideNotice.Kind.REMINDER))
    new_recipients = recipients.difference(notice.participation_id for notice in notices)
    notices.extend(RideNotice.objects.bulk_create([
        RideNotice(participation_id=pk, kind=RideNotice.Kind.REMINDER) for pk in sorted(new_recipients)
    ]))
    RideMailDelivery.objects.bulk_create([RideMailDelivery(notice=notice) for notice in notices])
    return len(notices)


def queue_due_reminders(*, now=None):
    now = now or timezone.now()
    cutoff = _cutoff(now)
    if cutoff is None:
        return 0
    due = _unreminded(cutoff, now)
    return sum(_queue_for_case(pk, now) for pk in due.values_list("case_id", flat=True).distinct())
