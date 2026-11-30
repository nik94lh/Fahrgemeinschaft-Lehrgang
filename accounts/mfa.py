from base64 import b32decode, b32encode, urlsafe_b64encode
from hmac import digest
from secrets import token_bytes

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.utils.crypto import constant_time_compare
from django.views.decorators.debug import sensitive_variables

from .models import AdminMFA, AdminMFAPolicy


MFA_VERIFIED = "bms_admin_mfa_verified"
LOGIN_CHALLENGE = "bms_admin_mfa_login"
SETUP_CHALLENGE = "bms_admin_mfa_setup"
CHALLENGE_SECONDS = 5 * 60
TOTP_STEP_SECONDS = 30


def factor_for(user):
    return AdminMFA.objects.filter(user_id=user.pk).first()


def portal_policy():
    return AdminMFAPolicy.objects.filter(pk=1).first() or AdminMFAPolicy()


def setup_required(factor):
    if factor is None:
        return settings.BMS_ADMIN_MFA_REQUIRED or portal_policy().required
    return not factor.secret_encrypted


@sensitive_variables()
def _cipher():
    key = digest(settings.SECRET_KEY.encode("utf-8"), b"bms:admin-totp-encryption:v1", "sha256")
    return Fernet(urlsafe_b64encode(key))


@sensitive_variables()
def new_secret():
    return _cipher().encrypt(b32encode(token_bytes(20))).decode("ascii")


@sensitive_variables()
def decrypt_secret(encrypted):
    try:
        return _cipher().decrypt(encrypted.encode("ascii")).decode("ascii")
    except (InvalidToken, ValueError):
        return None


@sensitive_variables()
def verified_step(encrypted, code, now, *, last_step=None):
    secret = decrypt_secret(encrypted)
    if secret is None:
        return None
    key = b32decode(secret)
    current_step = int(now.timestamp()) // TOTP_STEP_SECONDS
    # Accept adjacent time steps for clock drift, with an increasing replay floor.
    for step in (current_step + 1, current_step, current_step - 1):
        if step < 0 or (last_step is not None and step <= last_step):
            continue
        mac = digest(key, step.to_bytes(8, "big"), "sha1")
        offset = mac[-1] & 15
        number = int.from_bytes(mac[offset:offset + 4], "big") & 0x7fffffff
        if constant_time_compare(f"{number % 1_000_000:06d}", code):
            return step
    return None
