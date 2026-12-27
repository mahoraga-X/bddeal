"""Security utilities: upload validation, rate limiting, audit logging, and chat safety."""

import os
import re
import uuid
from functools import wraps

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from PIL import Image, UnidentifiedImageError

from apps.core.models import AuditLog

ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB

OFF_PLATFORM_PATTERNS = [
    re.compile(r"\b(?:\+?88)?01[3-9]\d{8}\b"),  # BD mobile numbers
    re.compile(r"\b(bkash|nagad|rocket|upay|whatsapp|telegram|pay\s*outside|send\s*money)\b", re.I),
    re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"),
    re.compile(r"https?://\S+", re.I),
]


def get_client_ip(request) -> str | None:
    """Extract client IP safely for audit logs and rate limiting."""
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def record_audit_log(actor, action: str, target_type: str, target_id, metadata=None, request=None):
    """Create an immutable audit log entry."""
    return AuditLog.objects.create(
        actor=actor if (actor and getattr(actor, "is_authenticated", False)) else None,
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        metadata=metadata or {},
        ip_address=get_client_ip(request) if request else None,
    )


def validate_uploaded_image(uploaded_file) -> None:
    """Verify extension, size, and actual image payload via Pillow."""
    if not uploaded_file:
        return
    if uploaded_file.size > MAX_IMAGE_BYTES:
        raise ValidationError("Image file size must not exceed 5 MB.")
    ext = os.path.splitext(uploaded_file.name or "")[1].lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValidationError("Unsupported image format. Allowed: JPG, JPEG, PNG, WEBP.")
    try:
        pos = uploaded_file.tell()
        img = Image.open(uploaded_file)
        img.verify()
        uploaded_file.seek(pos)
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ValidationError("Uploaded file is not a valid image.") from exc


def safe_upload_filename(original_name: str) -> str:
    """Return a sanitized UUID filename preserving a safe extension."""
    ext = os.path.splitext(original_name or "")[1].lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        ext = ".jpg"
    return f"{uuid.uuid4().hex}{ext}"


def detect_off_platform_contact(text: str) -> bool:
    """Detect phone numbers, payment wallet names, emails, or URLs in chat messages."""
    if not text:
        return False
    return any(pattern.search(text) for pattern in OFF_PLATFORM_PATTERNS)


def check_rate_limit(key: str, limit: int, window_seconds: int) -> bool:
    """Increment rate-limit counter; return True if allowed, False if exceeded."""
    current = cache.get(key)
    if current is None:
        cache.set(key, 1, timeout=window_seconds)
        return True
    if current >= limit:
        return False
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, int(current) + 1, timeout=window_seconds)
    return True


def rate_limit(scope: str, limit: int = 30, window_seconds: int = 60):
    """Decorator applying per-IP/user rate limits on POST or sensitive endpoints."""

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            identity = (
                f"u:{request.user.id}"
                if getattr(request, "user", None) and request.user.is_authenticated
                else f"ip:{get_client_ip(request) or 'anon'}"
            )
            cache_key = f"rl:{scope}:{identity}"
            if not check_rate_limit(cache_key, limit=limit, window_seconds=window_seconds):
                return HttpResponse(
                    "Too many requests. Please wait a moment and try again.",
                    status=429,
                )
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator
