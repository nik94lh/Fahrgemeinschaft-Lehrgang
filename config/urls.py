from pathlib import Path

from django.contrib.auth.views import LogoutView
from django.http import FileResponse, JsonResponse
from django.urls import path
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_safe

from accounts import views as account_views
from accounts.mfa_policy_views import admin_mfa_policy
from accounts.mfa_views import account_mfa_challenge, account_mfa_setup
from bookings import views
from bookings.booking_create import booking_create
from bookings.booking_delete_view import booking_delete
from bookings.booking_detail import booking_detail
from bookings.booking_edit import booking_edit
from bookings.brigades import brigade_edit, brigades
from bookings.calendar import calendar, calendar_detail
from bookings.participant_views import booking_participant
from bookings.people import people
from bookings.review_actions import review_detail
from bookings.ride_history import ride_history
from bookings.ride_inquiry_views import ride_automation, ride_inquiry_start, ride_notice_resend
from bookings.ride_management import ride_confirm, ride_remove, ride_restore
from bookings.ride_inspection import ride_inspection
from bookings.ride_portal import ride_portal, ride_portal_reply, ride_portal_script
from bookings.ride_settings import rides_settings, workspace_settings
from bookings.ride_text_views import ride_text_editor
from bookings.ride_simulation import (
    ride_simulation,
    ride_simulation_open,
    ride_simulation_response,
    ride_simulation_script,
)
from bookings.rides import ride_detail, rides, rides_sync
from bookings.statistics import statistics
from bookings.system_status import workspace_status
from bookings.workspace_search import workspace_search
from mailimport.mailbox_trust_views import mailbox_trust
from mailimport.mailbox_views import mailbox_view
from mailimport.outbound_views import outbound_probe, outbound_settings
from mailimport.receipt_views import mail_receipt, mail_receipt_approve_batch, mail_receipt_recheck, mail_receipts
from mailimport.views import manual_import, preview, sample_eml

from .legal_pages import legal_draft, legal_notice, legal_settings_save, privacy_notice


@require_safe
def health(request):
    return JsonResponse({"status": "ok"})


@require_safe
@cache_control(public=True, max_age=3600)
def live_script(request):
    return FileResponse(Path(__file__).with_name("live.js").open("rb"), content_type="text/javascript; charset=utf-8")


@require_safe
@cache_control(public=True, max_age=3600)
def workspace_chrome_script(request):
    return FileResponse(
        Path(__file__).with_name("workspace_chrome.js").open("rb"), content_type="text/javascript; charset=utf-8",
    )


@require_safe
@cache_control(public=True, max_age=3600)
def rights_script(request):
    return FileResponse(Path(__file__).with_name("rights.js").open("rb"), content_type="text/javascript; charset=utf-8")


@require_safe
@cache_control(public=True, max_age=3600)
def favicon(request):
    return FileResponse(Path(__file__).with_name("favicon.png").open("rb"), content_type="image/png")


urlpatterns = [
    path("impressum/", legal_notice, name="legal_notice"),
    path("datenschutz/", privacy_notice, name="privacy_notice"),
    path("teilnahme/", ride_portal, name="ride_portal"),
    path("teilnahme/antwort/", ride_portal_reply, name="ride_portal_reply"),
    path("teilnahme/code.js", ride_portal_script, name="ride_portal_script"),
    path("assets/live.js", live_script, name="live_script"),
    path("assets/rights.js", rights_script, name="rights_script"),
    path("assets/workspace-chrome.js", workspace_chrome_script, name="workspace_chrome_script"),
    path("assets/ride-simulation.js", ride_simulation_script, name="ride_simulation_script"),
    path("favicon.png", favicon, name="favicon"),
    path("anmelden/", account_views.WorkspaceLoginView.as_view(), name="login"),
    path("anmelden/zweitfaktor/", account_mfa_challenge, name="account_mfa_challenge"),
    path("abmelden/", LogoutView.as_view(), name="logout"),
    path("konto/", account_views.account_home, name="account"),
    path("konto/passwort/", account_views.AccountPasswordChangeView.as_view(), name="account_password_change"),
    path("konto/zweitfaktor/", account_mfa_setup, name="account_mfa_setup"),
    path("benutzer/", account_views.account_list, name="account_list"),
    path("benutzer/neu/", account_views.account_create, name="account_create"),
    path("benutzer/<int:user_id>/", account_views.account_edit, name="account_edit"),
    path("benutzer/<int:user_id>/admin-recht/", account_views.account_admin_role, name="account_admin_role"),
    path("benutzer/<int:user_id>/passwort/", account_views.account_password_reset, name="account_password_reset"),
    path("", views.overview, name="overview"),
    path("buchungen/", views.bookings, name="bookings"),
    path("buchungen/neu/", booking_create, name="booking_create"),
    path("buchungen/<int:seat_id>/", booking_detail, name="booking_detail"),
    path("buchungen/<int:seat_id>/bearbeiten/", booking_edit, name="booking_edit"),
    path("buchungen/<int:seat_id>/loeschen/", booking_delete, name="booking_delete"),
    path("buchungen/<int:seat_id>/teilnehmer/", booking_participant, name="booking_participant"),
    path("personen/", people, name="people"),
    path("statistik/", statistics, name="statistics"),
    path("suche/", workspace_search, name="workspace_search"),
    path("systemstatus/", workspace_status, name="workspace_status"),
    path("einstellungen/", workspace_settings, name="workspace_settings"),
    path("einstellungen/sicherheit/", admin_mfa_policy, name="admin_mfa_policy"),
    path("einstellungen/rechtliches/", legal_settings_save, name="legal_settings_save"),
    path("einstellungen/teilnahmetexte/", ride_text_editor, name="ride_text_editor"),
    path("einstellungen/impressum-entwurf/", legal_draft, name="legal_draft"),
    path("kalender/", calendar, name="calendar"),
    path("kalender/<int:session_id>/", calendar_detail, name="calendar_detail"),
    path("fahrgemeinschaften/", rides, name="rides"),
    path("fahrgemeinschaften/verlauf/", ride_history, name="ride_history"),
    path("fahrgemeinschaften/abgleichen/", rides_sync, name="rides_sync"),
    path("fahrgemeinschaften/automatik/", ride_automation, name="ride_automation"),
    path("fahrgemeinschaften/einstellungen/", rides_settings, name="rides_settings"),
    path("fahrgemeinschaften/simulation/", ride_simulation, name="ride_simulation"),
    path("fahrgemeinschaften/simulation/antwort/", ride_simulation_open, name="ride_simulation_open"),
    path(
        "fahrgemeinschaften/simulation/antwort/<int:invitation_id>/",
        ride_simulation_response,
        name="ride_simulation_response",
    ),
    path("fahrgemeinschaften/<int:case_id>/", ride_detail, name="ride_detail"),
    path("fahrgemeinschaften/<int:case_id>/einsicht/", ride_inspection, name="ride_inspection"),
    path("fahrgemeinschaften/<int:case_id>/entfernen/", ride_remove, name="ride_remove"),
    path("fahrgemeinschaften/<int:case_id>/wiederherstellen/", ride_restore, name="ride_restore"),
    path("fahrgemeinschaften/<int:case_id>/fahrt-bestaetigen/", ride_confirm, name="ride_confirm"),
    path("fahrgemeinschaften/<int:case_id>/testabfrage/", ride_inquiry_start, name="ride_inquiry_start"),
    path("fahrgemeinschaften/<int:case_id>/abfrage/", ride_inquiry_start, {"is_test": False}, name="ride_live_inquiry_start"),
    path("fahrgemeinschaften/<int:case_id>/nachricht/<int:notice_id>/erneut/", ride_notice_resend, name="ride_notice_resend"),
    path("feuerwehren/", brigades, name="brigades"),
    path("feuerwehren/neu/", brigade_edit, name="brigade_create"),
    path("feuerwehren/<int:brigade_id>/", brigade_edit, name="brigade_edit"),
    path("klaerung/", views.review, name="review"),
    path("klaerung/<int:event_id>/", review_detail, name="review_detail"),
    path("vorschau/", preview, name="preview"),
    path("importieren/", manual_import, name="manual_import"),
    path("testmail.eml", sample_eml, name="sample_eml"),
    path("postfach/", mailbox_view, name="mailbox"),
    path("postfach/importfreigabe/", mailbox_trust, name="mailbox_trust"),
    path("postfach/versand/", outbound_settings, name="outbound_settings"),
    path("postfach/versand/verbindung-pruefen/", outbound_probe, name="outbound_probe"),
    path("mail-eingang/", mail_receipts, name="mail_receipts"),
    path("mail-eingang/uebernehmen/", mail_receipt_approve_batch, name="mail_receipt_approve_batch"),
    path("mail-eingang/<int:receipt_id>/", mail_receipt, name="mail_receipt"),
    path("mail-eingang/<int:receipt_id>/adresse-pruefen/", mail_receipt_recheck, name="mail_receipt_recheck"),
    path("health/", health, name="health"),
]
