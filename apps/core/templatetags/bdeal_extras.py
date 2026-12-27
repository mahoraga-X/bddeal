"""Custom template filters and helpers for BDeal."""

from decimal import ROUND_HALF_UP, Decimal

from django import template
from django.conf import settings

register = template.Library()


@register.filter
def bdt(value) -> str:
    """Format monetary amount using configured BDeal currency symbol (৳)."""
    symbol = settings.BDEAL_CONFIG.get("CURRENCY_SYMBOL", "৳")
    if value is None or value == "":
        return f"{symbol}0.00"
    dec = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{symbol}{dec:,.2f}"


@register.filter
def has_role(user, role_code: str) -> bool:
    """Check whether an authenticated user holds an active role."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    return user.has_role(role_code)


@register.filter
def get_item(mapping, key):
    """Safely look up a dictionary key in templates."""
    if isinstance(mapping, dict):
        return mapping.get(key, "")
    return ""


@register.filter
def pct(value, total) -> int:
    """Compute bounded integer percentage for progress bars and charts."""
    try:
        v = float(value)
        t = float(total)
        if t <= 0:
            return 0
        return max(0, min(100, round((v / t) * 100)))
    except (TypeError, ValueError):
        return 0
