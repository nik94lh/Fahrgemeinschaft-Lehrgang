"""Editable text for participation messages and the participant portal."""

from django.views.decorators.debug import sensitive_variables

from .models import RideConfiguration, RideNotice
from .ride_segments import BERLIN


PORTAL_TEXT_KEY = "portal"
DEFAULT_RIDE_TEXTS = {
    RideNotice.Kind.INVITATION: {
        "subject": "Mögliche Fahrgemeinschaft",
        "body": (
            "Für deinen Lehrgang kommt eine Fahrgemeinschaft infrage. "
            "Gib bitte an, ob du Interesse an der Fahrgemeinschaft hast. "
            "Bei einer Zusage wählst du die Kontaktwege, die du freigeben willst."
        ),
    },
    RideNotice.Kind.REMINDER: {
        "subject": "Erinnerung zur Fahrgemeinschaft",
        "body": (
            "Hast du Interesse an einer gemeinsamen Fahrt zur Feuerwehrschule? "
            "Deine Antwort steht noch aus. Gib uns bitte kurz Bescheid, auch wenn du lieber allein fährst."
        ),
    },
    RideNotice.Kind.CONTACTS: {
        "subject": "Kontakte freigegeben",
        "body": (
            "Mindestens zwei Personen haben zugesagt. Die Kontaktdaten sind im Portal verfügbar. "
            "Melde dich im Teilnahmeportal an, um die freigegebenen Kontaktdaten zu sehen und euch abzusprechen."
        ),
    },
    RideNotice.Kind.NEW_PEER: {
        "subject": "Weitere Zusage",
        "body": (
            "Eine weitere Person hat zugesagt und ihre Kontaktdaten freigegeben. "
            "Die aktualisierte Kontaktliste findest du im Teilnahmeportal."
        ),
    },
    RideNotice.Kind.WITHDRAWAL: {
        "subject": "Rückmeldung zur Fahrgemeinschaft geändert",
        "body": "Eine Zusage wurde nachträglich zurückgezogen. Die Kontaktliste wurde aktualisiert. "
                "Den aktuellen Stand findest du im Teilnahmeportal.",
    },
    RideNotice.Kind.ACCESS: {
        "subject": "Neuer Zugangscode zur Fahrgemeinschaft",
        "body": (
            "Du hast einen neuen Code für das Teilnahmeportal angefordert. "
            "Dort findest du den aktuellen Stand deiner Fahrgemeinschaft."
        ),
    },
    PORTAL_TEXT_KEY: {
        "access_hint": "Deinen Einmalcode findest du in der E-Mail.",
        "reply_question": "Hast du Interesse an der Fahrgemeinschaft?",
        "waiting_hint": "Die Kontakte erscheinen, sobald eine weitere Person zustimmt.",
        "contacts_heading": "Kontakte der anderen",
    },
}


def ride_texts(kind, *, overrides=None):
    if overrides is None:
        overrides = RideConfiguration.objects.filter(pk=1).values_list("text_overrides", flat=True).first() or {}
    return DEFAULT_RIDE_TEXTS[kind] | overrides.get(kind, {})


@sensitive_variables()
def render_ride_mail(text, *, name, course, school, period, portal, code, is_test=False, code_expires_at=None):
    link = f"{portal}#{code}"
    prefix = "Testvorschau · " if is_test else ""
    validity = ""
    if code_expires_at is not None:
        expiry = code_expires_at.astimezone(BERLIN)
        validity = f" und bis {expiry:%d.%m.%Y um %H:%M} Uhr gültig"
    return {
        "subject": f"{prefix}{text['subject']} · {school} · {period}",
        "body": (
            f"Hallo {name},\n\n"
            f"{course} · {school} · {period}\n\n"
            f"{text['body']}\n\n"
            f"Direkt zum Teilnahmeportal: {link}\n"
            f"Alternativ öffne {portal} und gib deinen persönlichen Zugangscode ein: {code}\n"
            f"Der Zugangscode ist einmal verwendbar{validity}."
        ),
        "link": link,
        "code": code,
    }
