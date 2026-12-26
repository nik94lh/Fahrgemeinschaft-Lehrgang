from datetime import timedelta
from ipaddress import IPv6Address, ip_address
from math import ceil
from unicodedata import normalize

from django.conf import settings
from django.db.models import F
from django.utils import timezone
from django.utils.crypto import salted_hmac

from .models import LoginAttemptBucket


ATTEMPT_LIMIT = 10
WINDOW = timedelta(minutes=1)
CLEANUP_BATCH = 64


def _canonical_address(value):
    try:
        address = ip_address(value.strip())
    except ValueError:
        return None
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.packed.hex()


def client_address(request, *, group_ipv6=False):
    # RequestSecurityMiddleware has already removed untrusted forwarding headers.
    address = None
    if settings.HTTPS:
        forwarded = request.headers.get("X-Forwarded-For", "").rsplit(",", 1)[-1]
        address = _canonical_address(forwarded)
    if not address:
        address = _canonical_address(request.META.get("REMOTE_ADDR", "")) or "unknown"
    # A rotating IPv6 interface identifier should not create fresh mail budgets.
    return address[:16] if group_ipv6 and len(address) == 32 else address


def _clean_expired_buckets(window_start):
    # Keep the preceding window briefly for requests crossing a minute boundary.
    expired_keys = list(
        LoginAttemptBucket.objects.filter(window_start__lt=window_start - WINDOW)
        .order_by("window_start").values_list("pk", flat=True)[:CLEANUP_BATCH]
    )
    if expired_keys:
        LoginAttemptBucket.objects.filter(pk__in=expired_keys).delete()


def _reserve_bucket(scope, subject, window_start, limit=ATTEMPT_LIMIT):
    key = salted_hmac(
        scope, f"{window_start.isoformat()}:{subject}", algorithm="sha256",
    ).hexdigest()
    bucket, created = LoginAttemptBucket.objects.get_or_create(
        pk=key, defaults={"window_start": window_start, "attempts": 1},
    )
    # The database tests the cap and increments in the same write across workers.
    if created or bucket.attempts >= limit:
        return created
    return LoginAttemptBucket.objects.filter(pk=key, attempts__lt=limit).update(
        attempts=F("attempts") + 1,
    )


def reserve_login_attempt(request, *, scope, account_identifier=None, group_ipv6=False, shared_limit=None):
    """Reserve attempts across all workers, with separate budgets for each login surface."""
    now = timezone.now()
    window_start = now.replace(second=0, microsecond=0)
    address = client_address(request, group_ipv6=group_ipv6)
    # An exhausted network cannot consume the shared pool. Once that pool is
    # empty, do not create more address-specific e-mail buckets or queue work.
    if (
        not _reserve_bucket(scope, address, window_start)
        or (shared_limit and not _reserve_bucket(f"{scope}.shared", "all", window_start, shared_limit))
        or (account_identifier and not _reserve_bucket(f"{scope}.account", account_identifier, window_start))
    ):
        return ceil((window_start + WINDOW - now).total_seconds())
    _clean_expired_buckets(window_start)
    return None


def login_retry_after(request):
    username = request.POST.get("username", "").strip()
    account = normalize("NFKC", username).casefold() if 0 < len(username) <= 150 else None
    return reserve_login_attempt(request, scope="accounts.login-throttle", account_identifier=account)
