"""Opt-in SMTP transport for queued ride messages."""

import base64
import hashlib
import hmac
import json
import os
import re
import smtplib
import socket
import ssl
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import format_datetime
from enum import StrEnum

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from .email_address import normalize_contact_email
from .imap_network import resolve_public_host, validate_public_hostname
from .mailbox_settings import _cipher as _imap_cipher
from .models import MailboxConfiguration, OutboundMailConfiguration


_TIMEOUT = 10
_PROBE_TIMEOUT = 4
_PROBE_ADDRESS_LIMIT = 2
_MESSAGE_ID = re.compile(r"<[A-Za-z0-9._%+:-]+@[A-Za-z0-9.-]+>")
_INPUT_SLOTS = {
    OutboundMailConfiguration.SenderSource.INPUT_ONE: MailboxConfiguration.Slot.FIRST,
    OutboundMailConfiguration.SenderSource.INPUT_TWO: MailboxConfiguration.Slot.SECOND,
    OutboundMailConfiguration.SenderSource.INPUT_THREE: MailboxConfiguration.Slot.THIRD,
    OutboundMailConfiguration.SenderSource.INPUT_FOUR: MailboxConfiguration.Slot.FOURTH,
}


class SMTPDeliveryError(RuntimeError):
    """An SMTP failure with a message safe to display or store."""


class SMTPFailureStage(StrEnum):
    CONFIGURATION = "configuration"
    DNS = "dns"
    CONNECTION = "connection"
    TLS = "tls"
    AUTHENTICATION = "authentication"
    LOGIN = "login"


class SMTPConnectionError(SMTPDeliveryError):
    def __init__(self, stage: SMTPFailureStage, message: str):
        super().__init__(message)
        self.stage = stage


class SMTPDeliveryUncertain(SMTPDeliveryError):
    """The connection was lost before the result of sending was known."""


class SMTPReleaseBlocked(SMTPDeliveryError):
    """The current release prevents this attempt from being sent."""


class SMTPPilotRecipientBlocked(SMTPReleaseBlocked):
    """The recipient is outside the configured pilot allowlist."""


@dataclass(frozen=True, slots=True)
class SenderCredentials:
    username: str
    password: str = field(repr=False)
    identity: str = ""
    source_host: str = ""


@dataclass(frozen=True, slots=True)
class _Sender:
    host: str
    port: int
    security: str
    sender_address: str
    credentials: SenderCredentials


def valid_smtp_login(value):
    return bool(value) and all(" " <= character <= "~" for character in value)


@sensitive_variables()
def _smtp_cipher():
    key = hmac.digest(settings.SECRET_KEY.encode("utf-8"), b"bms:smtp-password-encryption:v1", "sha256")
    return Fernet(base64.urlsafe_b64encode(key))


@sensitive_variables()
def encrypt_smtp_password(password):
    return _smtp_cipher().encrypt(password.encode("utf-8")).decode("ascii")


@sensitive_variables()
def decrypt_smtp_password(ciphertext):
    try:
        return _smtp_cipher().decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeError):
        return ""


@sensitive_variables()
def linked_sender_credentials(source):
    """Read explicitly selected input credentials without enabling inbound polling."""
    slot = _INPUT_SLOTS.get(source)
    if slot is None:
        return None

    record = MailboxConfiguration.objects.filter(pk=slot).first()
    if record is not None:
        host, port, username = record.host, str(record.port), record.username
        try:
            password = _imap_cipher().decrypt(record.encrypted_password.encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeError):
            return None
    elif slot == MailboxConfiguration.Slot.FIRST:
        host = os.environ.get("BMS_IMAP_HOST", "")
        port = os.environ.get("BMS_IMAP_PORT", "993")
        username = os.environ.get("BMS_IMAP_USERNAME", "")
        password = os.environ.get("BMS_IMAP_PASSWORD", "")
    else:
        return None

    host = host.strip().rstrip(".").lower()
    if not host or not valid_smtp_login(username) or not valid_smtp_login(password):
        return None
    identity = hashlib.sha256(json.dumps([slot, host, port, username]).encode("ascii")).hexdigest()
    return SenderCredentials(username, password, identity=identity, source_host=host)


def linked_smtp_host_allowed(host, source_host):
    return host == source_host or host in getattr(settings, "BMS_SMTP_LINKED_HOSTS", ())


@sensitive_variables()
def _sender_from_configuration(config):
    if config is None:
        return None
    try:
        host = validate_public_hostname(config.host)
        if config.sender_source == OutboundMailConfiguration.SenderSource.SEPARATE:
            password = decrypt_smtp_password(config.encrypted_password)
            credentials = SenderCredentials(config.username, password)
        else:
            credentials = linked_sender_credentials(config.sender_source)
            if (
                credentials is None or credentials.identity != config.linked_identity
                or not linked_smtp_host_allowed(host, credentials.source_host)
            ):
                return None
    except ValueError:
        return None
    address = normalize_contact_email(config.sender_address)
    if (
        not address or not 1 <= config.port <= 65535 or config.security not in OutboundMailConfiguration.Security.values
        or not valid_smtp_login(credentials.username) or not valid_smtp_login(credentials.password)
    ):
        return None
    return _Sender(host, config.port, config.security, address, credentials)


def _ride_recipient(value):
    address = normalize_contact_email(value)
    return address if address and not address.rpartition("@")[2].endswith(".invalid") else None


@sensitive_variables()
def parse_pilot_recipients(raw: str) -> frozenset[str] | None:
    """A missing list is unrestricted. An invalid list blocks every recipient."""
    raw = raw.strip()
    if not raw:
        return None
    recipients = set()
    for value in raw.split(","):
        address = _ride_recipient(value)
        if address is None:
            return frozenset()
        recipients.add(address)
    return frozenset(recipients)


def effective_release_mode(configuration: OutboundMailConfiguration | None) -> OutboundMailConfiguration.ReleaseMode:
    mode = OutboundMailConfiguration.ReleaseMode
    if configuration is None:
        return mode.OFF
    if configuration.release_mode:
        if not settings.HTTPS or configuration.release_mode not in mode.values:
            return mode.OFF
        return mode(configuration.release_mode)
    if not configuration.enabled or not getattr(settings, "BMS_SMTP_ENABLED", False):
        return mode.OFF
    legacy_pilot = getattr(settings, "BMS_SMTP_PILOT_RECIPIENTS", "").strip()
    return mode.PILOT if legacy_pilot else mode.REGULAR


def _outbound_configuration() -> OutboundMailConfiguration | None:
    return OutboundMailConfiguration.objects.filter(pk=1).first()


def _pilot_recipients(configuration: OutboundMailConfiguration | None) -> frozenset[str] | None:
    if configuration is None or not configuration.release_mode:
        return parse_pilot_recipients(getattr(settings, "BMS_SMTP_PILOT_RECIPIENTS", ""))
    if configuration.release_mode == OutboundMailConfiguration.ReleaseMode.PILOT:
        return parse_pilot_recipients(configuration.pilot_recipient_addresses) or frozenset()
    return None


def pilot_ride_recipients(configuration: OutboundMailConfiguration | None = None) -> frozenset[str] | None:
    if configuration is None:
        configuration = _outbound_configuration()
    return _pilot_recipients(configuration)


@sensitive_variables()
def outbound_enabled(*, configuration: OutboundMailConfiguration | None = None) -> bool:
    mode = OutboundMailConfiguration.ReleaseMode
    if configuration is None:
        configuration = _outbound_configuration()
    release = effective_release_mode(configuration)
    if release == mode.OFF:
        return False
    if configuration.release_mode and release == mode.PILOT and not _pilot_recipients(configuration):
        return False
    return _sender_from_configuration(configuration) is not None


@sensitive_variables()
def outbound_automation_enabled() -> bool:
    configuration = _outbound_configuration()
    return (
        effective_release_mode(configuration) == OutboundMailConfiguration.ReleaseMode.REGULAR
        and configuration.allow_automatic_inquiries
        and _sender_from_configuration(configuration) is not None
    )


def _probe_sender():
    configuration = _outbound_configuration()
    if configuration is not None and configuration.release_mode and not settings.HTTPS:
        return None
    return _sender_from_configuration(configuration)


def outbound_probe_available() -> bool:
    """Check the stored settings without opening a network connection."""
    return _probe_sender() is not None


class _SMTPConnection(smtplib.SMTP):
    def __init__(self, host, port, *, addresses, tls_context=None, timeout=_TIMEOUT):
        self.addresses = addresses
        self.tls_context = tls_context
        super().__init__(host, port, timeout=timeout)

    def _get_socket(self, host, port, timeout):
        # Connect to the validated addresses and keep the configured hostname for TLS.
        for family, kind, protocol, address in self.addresses[:4]:
            try:
                connection = socket.socket(family, kind, protocol)
            except OSError:
                continue
            try:
                connection.settimeout(timeout)
                connection.connect(address)
            except OSError:
                connection.close()
                continue
            if self.tls_context is None:
                return connection
            try:
                return self.tls_context.wrap_socket(connection, server_hostname=host)
            except OSError:
                connection.close()
                raise
        raise OSError("Keine geprüfte Adresse des SMTP-Servers ist erreichbar.")


@contextmanager
def _smtp_session(sender, *, probing=False):
    try:
        addresses = resolve_public_host(sender.host, sender.port)
    except (OSError, ValueError):
        raise SMTPConnectionError(
            SMTPFailureStage.DNS, "Die DNS-Prüfung des öffentlichen SMTP-Hosts ist fehlgeschlagen.",
        ) from None
    try:
        context = ssl.create_default_context()
    except (OSError, ValueError):
        raise SMTPConnectionError(
            SMTPFailureStage.TLS, "Die TLS-Prüfung für den SMTP-Server konnte nicht eingerichtet werden.",
        ) from None

    options = {}
    if probing:
        addresses = addresses[:_PROBE_ADDRESS_LIMIT]
        options["timeout"] = _PROBE_TIMEOUT
    implicit_tls = sender.security == OutboundMailConfiguration.Security.TLS
    try:
        connection = _SMTPConnection(
            sender.host, sender.port, addresses=addresses, tls_context=context if implicit_tls else None, **options,
        )
    except ssl.SSLError:
        raise SMTPConnectionError(
            SMTPFailureStage.TLS, "Die TLS-Verbindung zum SMTP-Server konnte nicht geprüft werden.",
        ) from None
    except (OSError, ValueError):
        raise SMTPConnectionError(
            SMTPFailureStage.CONNECTION, "Der SMTP-Server konnte nicht erreicht werden.",
        ) from None

    try:
        if not implicit_tls:
            try:
                connection.starttls(context=context)
            except (OSError, ValueError):
                raise SMTPConnectionError(
                    SMTPFailureStage.TLS, "Die TLS-Verbindung zum SMTP-Server konnte nicht geprüft werden.",
                ) from None
        try:
            connection.login(sender.credentials.username, sender.credentials.password)
        except smtplib.SMTPAuthenticationError:
            raise SMTPConnectionError(
                SMTPFailureStage.AUTHENTICATION, "Der SMTP-Server hat die SMTP-Anmeldung abgelehnt.",
            ) from None
        except (OSError, ValueError):
            raise SMTPConnectionError(
                SMTPFailureStage.LOGIN, "Die SMTP-Anmeldung ist fehlgeschlagen.",
            ) from None
        yield connection
    finally:
        with suppress(OSError):
            connection.quit()
        with suppress(OSError):
            connection.close()


@sensitive_variables()
def probe_outbound_connection() -> None:
    """Check TLS and SMTP authentication without starting a mail transaction."""
    sender = _probe_sender()
    if sender is None:
        raise SMTPConnectionError(
            SMTPFailureStage.CONFIGURATION, "Die gespeicherte Versandkonfiguration ist unvollständig oder nicht nutzbar.",
        )
    with _smtp_session(sender, probing=True):
        pass


@sensitive_variables()
def _send_message(connection, message, sender, recipient):
    try:
        refused = connection.send_message(message, from_addr=sender, to_addrs=[recipient])
    except smtplib.SMTPServerDisconnected:
        raise SMTPDeliveryUncertain("Es liegt keine Versandbestätigung des SMTP-Servers vor.") from None
    except smtplib.SMTPException:
        raise
    except OSError:
        raise SMTPDeliveryUncertain("Es liegt keine Versandbestätigung des SMTP-Servers vor.") from None
    if refused:
        raise SMTPDeliveryError("Der SMTP-Server hat die Empfängeradresse abgelehnt.")


@sensitive_variables()
def send_ride_mail(*, recipient: str, subject: str, body: str, message_id: str) -> None:
    """Send exactly one queued message and return once SMTP accepts it."""
    configuration = _outbound_configuration()
    if effective_release_mode(configuration) == OutboundMailConfiguration.ReleaseMode.OFF:
        raise SMTPReleaseBlocked("Der SMTP-Versand ist deaktiviert.")
    recipient = _ride_recipient(recipient)
    if not recipient:
        raise SMTPDeliveryError("Die Empfängeradresse ist für den SMTP-Versand ungültig.")
    pilot = _pilot_recipients(configuration)
    if pilot is not None and recipient not in pilot:
        raise SMTPPilotRecipientBlocked("Die Empfängeradresse ist für den Pilotversand nicht freigegeben.")
    if not _MESSAGE_ID.fullmatch(message_id):
        raise SMTPDeliveryError("Die Nachrichtenkennung ist ungültig.")
    sender = _sender_from_configuration(configuration)
    if sender is None:
        raise SMTPDeliveryError("Die SMTP-Zugangsdaten sind nicht verfügbar.")

    try:
        message = EmailMessage()
        message["From"] = sender.sender_address
        message["To"] = recipient
        message["Subject"] = subject
        message["Message-ID"] = message_id
        message["Date"] = format_datetime(timezone.now())
        message.set_content(body)

        with _smtp_session(sender) as connection:
            _send_message(connection, message, sender.sender_address, recipient)
    except smtplib.SMTPRecipientsRefused:
        raise SMTPDeliveryError("Der SMTP-Server hat die Empfängeradresse abgelehnt.") from None
    except (OSError, ValueError, TypeError):
        raise SMTPDeliveryError("Der SMTP-Server konnte den Versand nicht bestätigen.") from None
