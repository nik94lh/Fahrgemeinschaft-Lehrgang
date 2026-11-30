from django.conf import settings

from .models import MailboxConfiguration, MailboxImportPolicy


def approved_mailbox_source(slot, saved_source):
    if saved_source is not None:
        return saved_source
    return (
        settings.BMS_IMAP_TRUSTED_SOURCE_A if slot == MailboxConfiguration.Slot.FIRST
        else settings.BMS_IMAP_TRUSTED_SOURCE_B
    )


def mailbox_policy(slot):
    return MailboxImportPolicy.objects.filter(pk=slot).first() or MailboxImportPolicy(slot=slot)


def lock_mailbox_policy(slot):
    """Serialize configuration and approval writes for one inbox, even before its first approval."""
    policy, _ = MailboxImportPolicy.objects.select_for_update().get_or_create(pk=slot)
    return policy
