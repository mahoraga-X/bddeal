"""Core health check and utility views."""

from django.db import connections
from django.db.utils import OperationalError
from django.http import JsonResponse


def health_check(request):
    """Verify application and PostgreSQL/database connectivity."""
    db_ok = True
    db_vendor = connections["default"].vendor
    try:
        with connections["default"].cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except OperationalError:
        db_ok = False

    status_code = 200 if db_ok else 503
    return JsonResponse(
        {
            "status": "ok" if db_ok else "degraded",
            "database": {"connected": db_ok, "vendor": db_vendor},
        },
        status=status_code,
    )
