"""Security policy for the server-rendered BMS pages."""

from ipaddress import ip_address

from django.conf import settings
from django.core.files.uploadhandler import FileUploadHandler
from django.http import HttpResponse, HttpResponseBadRequest
from django.http.multipartparser import MultiPartParserError
from django.http.request import split_domain_port
from django.utils.cache import add_never_cache_headers, patch_vary_headers

from .portal_limits import PORTAL_BODY_LIMIT, PortalLimits


def _size_error(request, limit):
    try:
        declared_size = int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        return HttpResponseBadRequest()
    if declared_size < 0:
        return HttpResponseBadRequest()
    if declared_size > limit:
        return HttpResponse("Die Anfrage ist zu groß.", status=413, content_type="text/plain")
    return None


class _NoFileUploadHandler(FileUploadHandler):
    def new_file(self, *args, **kwargs):
        raise MultiPartParserError("This form does not accept files.")


class RequestSecurityMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        networks = settings.BMS_TRUSTED_PROXY_NETWORKS
        if networks:
            try:
                peer = ip_address(request.META.get("REMOTE_ADDR", ""))
            except ValueError:
                peer = None
            if peer is None or not any(peer in network for network in networks):
                request.META.pop("HTTP_X_FORWARDED_PROTO", None)
                request.META.pop("HTTP_X_FORWARDED_FOR", None)
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        error = _size_error(request, settings.DATA_UPLOAD_MAX_MEMORY_SIZE)
        if error is not None:
            return error
        if request.content_type == "multipart/form-data" and request.resolver_match.view_name not in {
            "preview", "manual_import",
        }:
            # File parts must be refused before access controls or CSRF inspect POST.
            request.upload_handlers = [_NoFileUploadHandler(request)]
        return None


def is_ride_portal_host(request):
    domain, _ = split_domain_port(request.META.get("HTTP_HOST", ""))
    return bool(settings.RIDE_PORTAL_HOST and domain == settings.RIDE_PORTAL_HOST)


class ContentPolicyMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
        self.portal_limits = PortalLimits()

    def __call__(self, request):
        participant = is_ride_portal_host(request)
        response = None
        if participant:
            if not self.portal_limits.accept(request):
                response = HttpResponse(
                    "Zu viele Anfragen. Bitte versuche es gleich erneut.",
                    status=429, content_type="text/plain", headers={"Retry-After": "1"},
                )
            elif request.META.get("HTTP_TRANSFER_ENCODING") or (
                request.method in {"POST", "PUT", "PATCH"} and not request.META.get("CONTENT_LENGTH")
            ):
                # The portal only accepts short forms of known length, never streamed uploads.
                response = HttpResponse(status=411, content_type="text/plain")
            else:
                response = _size_error(request, PORTAL_BODY_LIMIT)
        if response is None:
            response = self.get_response(request)
        if participant:
            response.headers.setdefault("Referrer-Policy", "no-referrer")
            response.headers.setdefault("X-Robots-Tag", "noindex, nofollow")
            add_never_cache_headers(response)
        if response.get("Content-Type", "").startswith("text/html"):
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; script-src 'self'; connect-src 'self'; form-action 'self'; "
                "base-uri 'none'; frame-ancestors 'none'",
            )
            patch_vary_headers(response, ("X-BMS-Live",))
            if request.headers.get("X-BMS-Live") == "1":
                add_never_cache_headers(response)
        return response
