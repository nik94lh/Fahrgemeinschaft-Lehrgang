from django.conf import settings

from .models import MailboxConfiguration, MailboxImportPolicy


def approved_mailbox_source(slot, saved_source):
    if saved_source is not None:
        return saved_source
    return {
        MailboxConfiguration.Slot.FIRST: settings.BMS_IMAP_TRUSTED_SOURCE_A,
        MailboxConfiguration.Slot.SECOND: settings.BMS_IMAP_TRUSTED_SOURCE_B,
        MailboxConfiguration.Slot.THIRD: settings.BMS_IMAP_TRUSTED_SOURCE_C,
        MailboxConfiguration.Slot.FOURTH: settings.BMS_IMAP_TRUSTED_SOURCE_D,
    }.get(slot, "")


def mailbox_policy(slot):
    return MailboxImportPolicy.objects.filter(pk=slot).first() or MailboxImportPolicy(slot=slot)


def lock_mailbox_policy(slot):
    """Serialize configuration and approval writes for one inbox, even before its first approval."""
    policy, _ = MailboxImportPolicy.objects.select_for_update().get_or_create(pk=slot)
    return policy
