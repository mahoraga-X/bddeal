"""Global template context processors and currency formatting."""

from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db.models import Q, Sum

from apps.messaging.models import Message, Notification
from apps.orders.models import Cart, CartItem


def format_currency(amount: Decimal | int | float | None) -> str:
    """Format monetary values using configured currency symbol (default BDT ৳)."""
    symbol = settings.BDEAL_CONFIG.get("CURRENCY_SYMBOL", "৳")
    if amount is None:
        amount = Decimal("0.00")
    dec = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{symbol}{dec:,.2f}"


def bdeal_globals(request):
    """Expose live BDeal navigation counters and defaults to all templates."""
    cart_count = 0
    unread_messages_count = 0
    unread_notifications_count = 0
    user_roles: list[str] = []

    if getattr(request, "user", None) and request.user.is_authenticated:
        user_roles = request.user.active_role_codes()
        cart_count = (
            CartItem.objects.filter(cart__user=request.user).aggregate(total=Sum("quantity"))[
                "total"
            ]
            or 0
        )
        unread_messages_count = (
            Message.objects.filter(
                Q(conversation__buyer=request.user) | Q(conversation__seller__user=request.user),
                is_read=False,
            )
            .exclude(sender=request.user)
            .count()
        )
        unread_notifications_count = Notification.objects.filter(
            user=request.user,
            is_read=False,
        ).count()
    elif getattr(request, "session", None) and request.session.session_key:
        cart = Cart.objects.filter(session_key=request.session.session_key).first()
        if cart:
            cart_count = cart.items.aggregate(total=Sum("quantity"))["total"] or 0

    return {
        "bdeal_currency": settings.BDEAL_CONFIG.get("DEFAULT_CURRENCY", "BDT"),
        "bdeal_currency_symbol": settings.BDEAL_CONFIG.get("CURRENCY_SYMBOL", "৳"),
        "header_cart_count": cart_count,
        "header_unread_messages": unread_messages_count,
        "header_unread_notifications": unread_notifications_count,
        "user_roles": user_roles,
    }
