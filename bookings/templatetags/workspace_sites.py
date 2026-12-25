from django import template
from django.conf import settings
from django.urls import reverse

from bookings.ride_participation import portal_enabled


register = template.Library()


@register.simple_tag
def workspace_sites(legal_links_available):
    sites = []
    if portal_enabled():
        sites.append(("Mitfahren", f"https://{settings.RIDE_PORTAL_HOST}{reverse('ride_portal')}"))
        if settings.RIDE_PORTAL_HOST == "mitfahren.bms-ab.de":
            sites.append(("Startseite", "https://bms-ab.de/"))
    if legal_links_available:
        sites.extend([("Impressum", reverse("legal_notice")), ("Datenschutz", reverse("privacy_notice"))])
    return sites
