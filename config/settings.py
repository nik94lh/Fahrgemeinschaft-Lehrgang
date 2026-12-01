"""Django settings for the isolated BMS development and test instances."""
import os
import re
from ipaddress import ip_network
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.environ.get("BMS_DEBUG") == "1"
HTTPS = os.environ.get("BMS_HTTPS") == "1"
BMS_PRODUCTION = os.environ.get("BMS_PRODUCTION") == "1"
BMS_ADMIN_MFA_REQUIRED = os.environ.get("BMS_ADMIN_MFA_REQUIRED") == "1"
BMS_IMAP_TRUSTED_SOURCE_A = os.environ.get("BMS_IMAP_TRUSTED_SOURCE_A", "").strip().lower()
BMS_IMAP_TRUSTED_SOURCE_B = os.environ.get("BMS_IMAP_TRUSTED_SOURCE_B", "").strip().lower()
BMS_IMAP_TRUSTED_SOURCE_C = os.environ.get("BMS_IMAP_TRUSTED_SOURCE_C", "").strip().lower()
BMS_IMAP_TRUSTED_SOURCE_D = os.environ.get("BMS_IMAP_TRUSTED_SOURCE_D", "").strip().lower()
try:
    BMS_TRUSTED_PROXY_NETWORKS = tuple(
        ip_network(value.strip())
        for value in os.environ.get("BMS_TRUSTED_PROXY_NETWORKS", "").split(",")
        if value.strip()
    )
except ValueError as error:
    raise ImproperlyConfigured("BMS_TRUSTED_PROXY_NETWORKS must contain IP addresses or networks.") from error
BMS_LEGAL_NOTICE_JSON = os.environ.get("BMS_LEGAL_NOTICE_JSON", "")
BMS_SMTP_ENABLED = os.environ.get("BMS_SMTP_ENABLED") == "1"
BMS_SMTP_PILOT_RECIPIENTS = os.environ.get("BMS_SMTP_PILOT_RECIPIENTS", "")
BMS_SMTP_LINKED_HOSTS = tuple(
    host.strip().lower().rstrip(".") for host in os.environ.get("BMS_SMTP_LINKED_HOSTS", "").split(",") if host.strip()
)
SECRET_KEY = os.environ.get("BMS_SECRET_KEY", "")
if BMS_PRODUCTION and not HTTPS:
    raise ImproperlyConfigured("Production mode requires HTTPS.")
if HTTPS and (DEBUG or len(SECRET_KEY) < 50 or SECRET_KEY.startswith("local-")):
    raise ImproperlyConfigured("HTTPS requires debug off and a non-default secret of at least 50 characters.")
if not SECRET_KEY:
    SECRET_KEY = "local-insecure-development-only"

ALLOWED_HOSTS = os.environ.get("BMS_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]").split(",")
RIDE_PORTAL_HOST = os.environ.get("BMS_RIDE_PORTAL_HOST", "").strip().lower()
if RIDE_PORTAL_HOST:
    if (
        not HTTPS
        or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", RIDE_PORTAL_HOST)
        or RIDE_PORTAL_HOST in ALLOWED_HOSTS
    ):
        raise ImproperlyConfigured("BMS_RIDE_PORTAL_HOST requires HTTPS and a separate exact hostname.")
    ALLOWED_HOSTS.append(RIDE_PORTAL_HOST)
CSRF_TRUSTED_ORIGINS = [
    origin for origin in os.environ.get("BMS_CSRF_TRUSTED_ORIGINS", "").split(",") if origin
]
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": [
            "django.template.context_processors.request",
            "accounts.access.workspace_permissions",
            "bookings.ride_inquiry_views.ride_automation_header",
            "config.legal_pages.legal_links",
            "config.version.version_context",
        ]},
    },
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "accounts",
    "bookings",
    "mailimport",
]
MIDDLEWARE = [
    "config.middleware.RequestSecurityMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "config.middleware.ContentPolicyMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "accounts.middleware.WorkspaceAccessMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "account"
LOGOUT_REDIRECT_URL = "login"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

if os.environ.get("DB_HOST"):
    db_password = os.environ["DB_PASSWORD"]
    if HTTPS and (not db_password or db_password == "local-bms-password"):
        raise ImproperlyConfigured("HTTPS requires a non-default database password.")
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ["DB_NAME"],
            "USER": os.environ["DB_USER"],
            "PASSWORD": db_password,
            "HOST": os.environ["DB_HOST"],
            "PORT": os.environ.get("DB_PORT", "5432"),
        }
    }
else:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LANGUAGE_CODE = "de-de"
TIME_ZONE = "Europe/Berlin"
USE_I18N = True
USE_TZ = True
EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"
DATA_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024

if HTTPS:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 3600
