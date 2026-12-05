"""Version and operating mode for the BMS workspace."""

from django.conf import settings


BMS_VERSION = "0.36.1"


def version_context(_request):
    return {"bms_version": BMS_VERSION, "bms_production": settings.BMS_PRODUCTION}
