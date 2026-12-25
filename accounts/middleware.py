from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.views import redirect_to_login
from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils.cache import add_never_cache_headers, patch_vary_headers

from config.middleware import is_ride_portal_host

from .access import can_action, can_edit, can_search, can_view, is_active_user, is_workspace_admin
from .mfa import MFA_VERIFIED, factor_for, setup_required
from .sessions import session_revision_is_current


PUBLIC_ROUTES = frozenset({
    "health", "live_script", "workspace_chrome_script", "rights_script", "favicon", "login", "account_mfa_challenge",
})
RIDE_PORTAL_ROUTES = frozenset({"ride_portal", "ride_portal_reply", "ride_portal_script"})
PUBLIC_LEGAL_ROUTES = frozenset({"legal_notice", "privacy_notice"})
TEST_ONLY_ROUTES = frozenset({
    "manual_import", "sample_eml", "ride_inquiry_start", "ride_simulation", "ride_simulation_open",
    "ride_simulation_response", "ride_simulation_script",
})
ACCOUNT_ROUTES = frozenset({"account", "account_password_change", "logout"})
MFA_SETUP_ROUTES = frozenset({"account", "account_mfa_setup", "logout"})
ADMIN_ROUTES = frozenset({
    "account_list", "account_create", "account_edit", "account_password_reset", "account_admin_role",
    "account_mfa_setup", "admin_mfa_policy", "ride_automation",
    "mailbox_trust", "outbound_settings", "outbound_probe", "legal_draft", "legal_settings_save", "ride_text_editor",
})
VIEW_ROUTES = {
    "overview": "overview",
    "bookings": "bookings",
    "booking_detail": "bookings",
    "booking_participant": "bookings",
    "people": "people",
    "statistics": "statistics",
    "calendar": "calendar",
    "calendar_detail": "calendar",
    "rides": "rides",
    "ride_history": "rides",
    "ride_detail": "rides",
    "rides_settings": "workspace_settings",
    "workspace_settings": "workspace_settings",
    "brigades": "brigades",
    "review": "review",
    "review_detail": "review",
    "preview": "preview",
    "sample_eml": "preview",
    "mailbox": "mailbox",
    "mail_receipts": "mail_receipts",
    "mail_receipt": "mail_receipts",
}
ACTION_ROUTES = {
    "booking_delete": ("delete_bookings",),
    "ride_remove": ("delete_rides",),
    "ride_inspection": ("inspect_rides",),
    "ride_inquiry_start": ("start_ride_inquiry",),
    "ride_live_inquiry_start": ("start_ride_inquiry", "send_ride_mail"),
    "ride_notice_resend": ("send_ride_mail",),
    "ride_simulation": ("start_ride_inquiry",),
    "ride_simulation_open": ("start_ride_inquiry",),
    "ride_simulation_response": ("start_ride_inquiry",),
    "ride_simulation_script": ("start_ride_inquiry",),
    "workspace_status": ("view_system_status",),
}
EDIT_ROUTES = {
    "booking_create": "bookings",
    "booking_edit": "bookings",
    "rides_sync": "rides",
    "ride_restore": "rides",
    "ride_confirm": "rides",
    "brigade_create": "brigades",
    "brigade_edit": "brigades",
    "manual_import": "preview",
    "mail_receipt_approve_batch": "mail_receipts",
    "mail_receipt_recheck": "mail_receipts",
}
EDIT_ON_POST = frozenset({
    "booking_participant", "ride_detail", "review_detail", "mailbox", "rides_settings", "workspace_settings",
})
BOOKING_EDIT_ROUTES = frozenset({"manual_import", "review_detail", "mail_receipt_approve_batch", "mail_receipt_recheck"})


def _allows_workspace_route(request, route):
    user = request.user
    if route == "workspace_search":
        return can_search(user)
    if route in ACTION_ROUTES:
        return all(can_action(user, action) for action in ACTION_ROUTES[route])
    if route in ACCOUNT_ROUTES:
        return True
    if route in ADMIN_ROUTES:
        return is_workspace_admin(user)

    edit_section = EDIT_ROUTES.get(route)
    if route in EDIT_ON_POST and request.method == "POST":
        edit_section = VIEW_ROUTES[route]
    if edit_section is not None:
        if not can_edit(user, edit_section):
            return False
        if route in BOOKING_EDIT_ROUTES or (
            route == "mailbox" and request.POST.get("action") != "save-functional-addresses"
        ):
            return can_edit(user, "bookings")
        return True

    view_section = VIEW_ROUTES.get(route)
    return view_section is not None and can_view(user, view_section)


class WorkspaceAccessMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        route = request.resolver_match.view_name
        if settings.BMS_PRODUCTION and route in TEST_ONLY_ROUTES:
            raise Http404
        if is_ride_portal_host(request):
            if settings.HTTPS and request.is_secure() and route in (RIDE_PORTAL_ROUTES | PUBLIC_LEGAL_ROUTES):
                return None
            raise Http404
        if route in RIDE_PORTAL_ROUTES:
            raise Http404
        if route in PUBLIC_LEGAL_ROUTES or (route in PUBLIC_ROUTES and route != "login"):
            return None
        if is_active_user(request.user) and not session_revision_is_current(request, request.user):
            logout(request)
        if route in PUBLIC_ROUTES:
            return None

        live_request = request.headers.get("X-BMS-Live") == "1"
        if is_workspace_admin(request.user):
            factor = factor_for(request.user)
            if factor is not None and factor.secret_encrypted and not request.session.get(MFA_VERIFIED):
                logout(request)
            elif setup_required(factor) and route not in MFA_SETUP_ROUTES:
                response = HttpResponse(status=401) if live_request else redirect("account_mfa_setup")
                add_never_cache_headers(response)
                patch_vary_headers(response, ("X-BMS-Live",))
                return response
        if not is_active_user(request.user):
            if live_request:
                response = HttpResponse(status=401)
            else:
                response = redirect_to_login(request.get_full_path(), settings.LOGIN_URL)
        elif not _allows_workspace_route(request, route):
            if live_request:
                response = HttpResponseForbidden("Für diese Seite fehlt die Berechtigung.", content_type="text/plain")
            else:
                response = render(request, "accounts/forbidden.html", status=403)
        else:
            return None

        add_never_cache_headers(response)
        patch_vary_headers(response, ("X-BMS-Live",))
        return response
