"""Messaging, second-hand offer negotiation, wanted board, and notifications views."""

from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.models import Role, SellerProfile
from apps.accounts.permissions import require_approved_seller
from apps.catalog.models import Category, Product
from apps.core.security import detect_off_platform_contact, rate_limit, record_audit_log
from apps.messaging.models import (
    Conversation,
    Message,
    Notification,
    PriceOffer,
    WantedRequest,
    WantedResponse,
)
from apps.orders.models import SellerOrder


def _can_access_conversation(user, conv: Conversation) -> bool:
    if conv.buyer_id == user.id or conv.seller.user_id == user.id:
        return True
    is_admin = user.is_superuser or user.has_role(Role.Code.ADMIN)
    return bool(is_admin and (conv.is_reported or conv.support_escalated))


def _approved_seller_profile(user):
    sp = getattr(user, "seller_profile", None)
    if sp and sp.verification_status == SellerProfile.VerificationStatus.APPROVED:
        return sp
    return None


@login_required
def inbox_view(request):
    """List conversations where the signed-in user is buyer or seller."""
    convs = (
        Conversation.objects.filter(Q(buyer=request.user) | Q(seller__user=request.user))
        .select_related("buyer", "seller", "product", "seller_order")
        .order_by("-last_message_at", "-created_at")
    )
    seller = _approved_seller_profile(request.user)
    return render(
        request,
        "messaging/inbox.html",
        {
            "conversations": convs,
            "seller": seller,
            "seller_nav": "messages",
            "active_nav": "messages",
        },
    )


@login_required
@require_POST
def start_conversation_view(request):
    """Start or resume a conversation from a product or order page."""
    product_id = request.POST.get("product_id")
    seller_order_id = request.POST.get("seller_order_id")

    product = None
    seller_order = None
    if product_id:
        product = get_object_or_404(Product.objects.select_related("seller"), id=product_id)
        seller = product.seller
    elif seller_order_id:
        seller_order = get_object_or_404(
            SellerOrder.objects.select_related("order", "seller"),
            id=seller_order_id,
        )
        if seller_order.order.buyer_id != request.user.id:
            raise PermissionDenied("Not your order.")
        seller = seller_order.seller
    else:
        messages.error(request, "Missing conversation context.")
        return redirect("messaging:inbox")

    if seller.user_id == request.user.id:
        messages.error(request, "You cannot message your own store.")
        return redirect("messaging:inbox")

    conv, _ = Conversation.objects.get_or_create(
        buyer=request.user,
        seller=seller,
        product=product,
        seller_order=seller_order,
    )
    return redirect("messaging:conversation_detail", conv_id=conv.id)


@login_required
@rate_limit("send_message", limit=40, window_seconds=60)
def conversation_detail_view(request, conv_id: int):
    """Conversation thread with live polling, off-platform warnings, and second-hand offers."""
    conv = get_object_or_404(
        Conversation.objects.select_related(
            "buyer", "seller", "seller__user", "product", "seller_order"
        ),
        id=conv_id,
    )
    if not _can_access_conversation(request.user, conv):
        raise PermissionDenied("You are not a participant in this conversation.")

    # Mark incoming messages read
    now = timezone.now()
    conv.messages.filter(is_read=False).exclude(sender=request.user).update(
        is_read=True, read_at=now
    )

    if request.method == "POST":
        body = (request.POST.get("body") or "").strip()
        if body:
            flagged = detect_off_platform_contact(body)
            Message.objects.create(
                conversation=conv,
                sender=request.user,
                body=body,
                contains_off_platform_warning=flagged,
            )
            conv.last_message_at = now
            conv.save(update_fields=["last_message_at", "updated_at"])
            recipient = conv.seller.user if request.user.id == conv.buyer_id else conv.buyer
            Notification.objects.create(
                user=recipient,
                kind=Notification.Kind.NEW_MESSAGE,
                title=f"New message from {request.user.full_name}",
                body=body[:120],
                link_url=f"/messages/{conv.id}/",
            )
        return redirect("messaging:conversation_detail", conv_id=conv.id)

    msgs = list(conv.messages.select_related("sender"))
    offers = list(conv.price_offers.select_related("proposed_by", "buyer"))
    has_warning = any(m.contains_off_platform_warning for m in msgs)

    return render(
        request,
        "messaging/conversation_detail.html",
        {
            "conv": conv,
            "chat_messages": msgs,
            "offers": offers,
            "has_warning": has_warning,
            "is_buyer": request.user.id == conv.buyer_id,
            "is_seller": request.user.id == conv.seller.user_id,
            "seller": _approved_seller_profile(request.user),
            "seller_nav": "messages",
            "active_nav": "messages",
        },
    )


@login_required
def conversation_poll_view(request, conv_id: int):
    """JSON polling endpoint returning messages newer than after_id without full page reload."""
    conv = get_object_or_404(Conversation.objects.select_related("seller"), id=conv_id)
    if not _can_access_conversation(request.user, conv):
        return JsonResponse({"error": "Forbidden"}, status=403)

    try:
        after_id = int(request.GET.get("after_id", 0))
    except ValueError:
        after_id = 0

    now = timezone.now()
    conv.messages.filter(is_read=False).exclude(sender=request.user).update(
        is_read=True, read_at=now
    )
    new_msgs = conv.messages.filter(id__gt=after_id).select_related("sender")
    payload = [
        {
            "id": m.id,
            "sender_id": m.sender_id,
            "sender_name": m.sender.full_name,
            "body": m.body,
            "created_at": m.created_at.strftime("%b %d, %H:%M"),
            "warning": m.contains_off_platform_warning,
        }
        for m in new_msgs
    ]
    return JsonResponse({"messages": payload})


@login_required
@require_POST
def report_conversation_view(request, conv_id: int):
    """Report a conversation for off-platform payment or abuse so admins can review it."""
    conv = get_object_or_404(Conversation.objects.select_related("seller"), id=conv_id)
    if request.user.id not in {conv.buyer_id, conv.seller.user_id}:
        raise PermissionDenied("Only conversation participants can report this thread.")
    conv.is_reported = True
    conv.support_escalated = True
    conv.report_reason = (
        request.POST.get("reason") or "Reported for safety / off-platform payment"
    ).strip()
    conv.save(update_fields=["is_reported", "support_escalated", "report_reason", "updated_at"])
    record_audit_log(
        actor=request.user,
        action="conversation.reported",
        target_type="Conversation",
        target_id=conv.id,
        metadata={"reason": conv.report_reason},
        request=request,
    )
    messages.warning(request, "Conversation reported to BDeal moderation team.")
    return redirect("messaging:conversation_detail", conv_id=conv.id)


@login_required
@require_POST
def create_price_offer_view(request, conv_id: int):
    """Submit an offer or counter-offer on a second-hand product conversation."""
    conv = get_object_or_404(Conversation.objects.select_related("product", "seller"), id=conv_id)
    if request.user.id not in {conv.buyer_id, conv.seller.user_id}:
        raise PermissionDenied("Not a participant.")
    if not conv.product or not conv.product.is_secondhand:
        messages.error(request, "Offers are supported only on second-hand listings.")
        return redirect("messaging:conversation_detail", conv_id=conv.id)

    try:
        price = Decimal(request.POST.get("offered_price", "0"))
        if price <= 0:
            raise InvalidOperation()
    except InvalidOperation:
        messages.error(request, "Enter a valid positive offer amount.")
        return redirect("messaging:conversation_detail", conv_id=conv.id)

    # Mark prior open offers on this conversation as countered
    conv.price_offers.filter(status=PriceOffer.Status.PENDING).update(
        status=PriceOffer.Status.COUNTERED
    )
    offer = PriceOffer.objects.create(
        conversation=conv,
        product=conv.product,
        buyer=conv.buyer,
        proposed_by=request.user,
        offered_price=price,
        status=PriceOffer.Status.PENDING,
    )
    recipient = conv.seller.user if request.user.id == conv.buyer_id else conv.buyer
    Notification.objects.create(
        user=recipient,
        kind=Notification.Kind.OFFER_UPDATE,
        title=f"New price offer: ৳{price:,.2f}",
        body=f"Offer on {conv.product.title}",
        link_url=f"/messages/{conv.id}/",
    )
    messages.success(request, f"Offer of ৳{offer.offered_price:,.2f} sent.")
    return redirect("messaging:conversation_detail", conv_id=conv.id)


@login_required
@require_POST
def respond_price_offer_view(request, offer_id: int):
    """Accept or reject a second-hand price offer (accepted price held 24h without locking stock)."""
    offer = get_object_or_404(
        PriceOffer.objects.select_related("conversation", "conversation__seller", "product"),
        id=offer_id,
    )
    conv = offer.conversation
    if request.user.id not in {conv.buyer_id, conv.seller.user_id}:
        raise PermissionDenied("Not authorized.")
    if offer.proposed_by_id == request.user.id:
        messages.error(request, "You cannot accept or reject your own offer.")
        return redirect("messaging:conversation_detail", conv_id=conv.id)
    if offer.status != PriceOffer.Status.PENDING:
        messages.info(request, "This offer is no longer pending.")
        return redirect("messaging:conversation_detail", conv_id=conv.id)

    decision = request.POST.get("decision")
    if decision == "accept":
        offer.status = PriceOffer.Status.ACCEPTED
        offer.accepted_expires_at = timezone.now() + timedelta(hours=24)
        offer.save(update_fields=["status", "accepted_expires_at", "updated_at"])
        Notification.objects.create(
            user=offer.buyer,
            kind=Notification.Kind.OFFER_UPDATE,
            title=f"Offer accepted: {offer.product.title}",
            body=f"৳{offer.offered_price:,.2f} held for you for 24 hours (subject to availability).",
            link_url=f"/products/{offer.product.slug}/",
        )
        messages.success(
            request, "Offer accepted for 24 hours (does not reserve stock until checkout)."
        )
    elif decision == "reject":
        offer.status = PriceOffer.Status.REJECTED
        offer.save(update_fields=["status", "updated_at"])
        messages.info(request, "Offer rejected.")
    return redirect("messaging:conversation_detail", conv_id=conv.id)


def wanted_board_view(request):
    """Wanted Board: browse open needs and post a new need if signed in."""
    if request.method == "POST":
        if not request.user.is_authenticated:
            return redirect("accounts:login")
        title = (request.POST.get("title") or "").strip()
        description = (request.POST.get("description") or "").strip()
        category_id = request.POST.get("category")
        try:
            budget = Decimal(request.POST.get("budget_max", "0"))
            if budget <= 0:
                raise InvalidOperation()
        except InvalidOperation:
            budget = None
        category = Category.objects.filter(id=category_id, is_active=True).first()
        if title and description and category and budget:
            WantedRequest.objects.create(
                requester=request.user,
                title=title,
                description=description,
                category=category,
                budget_max=budget,
            )
            messages.success(request, "Wanted request posted.")
            return redirect("messaging:wanted_board")
        messages.error(request, "Please fill all required Wanted Board fields.")

    requests_qs = (
        WantedRequest.objects.select_related("requester", "category")
        .prefetch_related("responses", "responses__seller", "responses__product")
        .order_by("status", "-created_at")
    )
    seller_products = []
    seller = (
        getattr(request.user, "seller_profile", None) if request.user.is_authenticated else None
    )
    if seller and seller.verification_status == SellerProfile.VerificationStatus.APPROVED:
        seller_products = list(
            Product.objects.filter(seller=seller, status=Product.Status.PUBLISHED)
        )

    return render(
        request,
        "messaging/wanted_board.html",
        {
            "wanted_requests": requests_qs,
            "categories": Category.objects.filter(is_active=True),
            "seller_products": seller_products,
            "active_nav": "wanted",
        },
    )


@require_approved_seller
@require_POST
def wanted_respond_view(request, wanted_id: int):
    """Approved seller responds to an open WantedRequest with one of their own listings."""
    wanted = get_object_or_404(WantedRequest, id=wanted_id, status=WantedRequest.Status.OPEN)
    seller = request.user.seller_profile
    product = get_object_or_404(
        Product,
        id=request.POST.get("product_id"),
        seller=seller,
        status=Product.Status.PUBLISHED,
    )
    WantedResponse.objects.get_or_create(
        wanted_request=wanted,
        product=product,
        defaults={
            "seller": seller,
            "message": (request.POST.get("message") or "").strip(),
        },
    )
    Notification.objects.create(
        user=wanted.requester,
        kind=Notification.Kind.NEW_MESSAGE,
        title=f"Seller response on '{wanted.title}'",
        body=f"{seller.store_name} suggested {product.title}.",
        link_url="/wanted/",
    )
    messages.success(request, "Response posted to Wanted Board.")
    return redirect("messaging:wanted_board")


@login_required
@require_POST
def wanted_close_view(request, wanted_id: int):
    """Close a WantedRequest owned by the requester."""
    wanted = get_object_or_404(WantedRequest, id=wanted_id)
    if wanted.requester_id != request.user.id:
        raise PermissionDenied("Only the poster can close this request.")
    wanted.status = WantedRequest.Status.CLOSED
    wanted.save(update_fields=["status", "updated_at"])
    messages.info(request, "Wanted request closed.")
    return redirect("messaging:wanted_board")


@login_required
def notifications_view(request):
    """View in-app notifications linked to user."""
    items = Notification.objects.filter(user=request.user).order_by("-created_at")[:50]
    return render(
        request,
        "messaging/notifications.html",
        {"notifications": items, "active_nav": "profile"},
    )


@login_required
@require_POST
def notification_read_view(request, notif_id: int):
    """Mark one notification as read."""
    notif = get_object_or_404(Notification, id=notif_id, user=request.user)
    notif.is_read = True
    notif.read_at = timezone.now()
    notif.save(update_fields=["is_read", "read_at", "updated_at"])
    if notif.link_url and notif.link_url.startswith("/"):
        return redirect(notif.link_url)
    return redirect("messaging:notifications")


@login_required
@require_POST
def notifications_read_all_view(request):
    """Mark all user notifications as read."""
    Notification.objects.filter(user=request.user, is_read=False).update(
        is_read=True,
        read_at=timezone.now(),
    )
    messages.success(request, "All notifications marked as read.")
    return redirect("messaging:notifications")
