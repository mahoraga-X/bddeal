"""Views for cart, wishlist, comparison, checkout, payments, orders, handover, relist, and reviews."""

import json
import uuid
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.accounts.models import Address, SellerProfile
from apps.accounts.permissions import require_approved_seller
from apps.catalog.models import Inventory, Product, ProductImage, ProductPriceHistory, WishlistItem
from apps.catalog.services import enrich_products, published_products_qs
from apps.core.security import (
    rate_limit,
    record_audit_log,
    safe_upload_filename,
    validate_uploaded_image,
)
from apps.messaging.models import Notification
from apps.orders.models import (
    CartItem,
    Order,
    OrderItem,
    OrderStatusHistory,
    RefundRequest,
    Review,
    SellerCommission,
    SellerOrder,
    Shipment,
)
from apps.orders.payments import get_payment_provider, sign_mock_webhook, verify_provider_callback
from apps.orders.services import (
    cancel_seller_suborder,
    create_checkout_order,
    evaluate_cart_summary,
    get_or_create_cart,
    issue_handover_code,
    process_payment_webhook,
    recalculate_product_rating,
    resolve_unit_price,
    verify_handover_code,
)


def cart_detail_view(request):
    """Display shopping cart with server-calculated totals and price-change alerts."""
    cart = get_or_create_cart(request)
    coupon_code = (request.GET.get("coupon") or "").strip()
    summary = evaluate_cart_summary(
        cart,
        user=request.user if request.user.is_authenticated else None,
        coupon_code=coupon_code,
    )
    return render(
        request,
        "orders/cart.html",
        {"cart": cart, "summary": summary, "coupon_code": coupon_code, "active_nav": "cart"},
    )


@require_POST
def cart_add_view(request, product_id: int):
    """Add a product to cart after verifying ownership, status, and stock."""
    product = get_object_or_404(
        Product.objects.select_related("seller"),
        id=product_id,
        status=Product.Status.PUBLISHED,
        seller__verification_status=SellerProfile.VerificationStatus.APPROVED,
    )
    if request.user.is_authenticated and product.seller.user_id == request.user.id:
        messages.error(request, "You cannot add your own product to your cart.")
        return redirect("catalog:product_detail", slug=product.slug)

    try:
        qty = max(1, int(request.POST.get("quantity", 1)))
    except ValueError:
        qty = 1

    inv = Inventory.objects.filter(product=product, variant=None).first()
    avail = inv.available_stock if inv else 0
    if avail <= 0:
        messages.error(request, "This product is currently sold out or reserved.")
        return redirect("catalog:product_detail", slug=product.slug)

    cart = get_or_create_cart(request)
    unit_price, _ = resolve_unit_price(
        request.user if request.user.is_authenticated else None,
        product,
    )
    item, created = CartItem.objects.get_or_create(
        cart=cart,
        product=product,
        variant=None,
        defaults={"quantity": min(qty, avail), "unit_price_snapshot": unit_price},
    )
    if not created:
        new_qty = item.quantity + qty
        if new_qty > avail:
            messages.warning(request, f"Only {avail} unit(s) available; cart adjusted.")
            new_qty = avail
        item.quantity = new_qty
        item.save(update_fields=["quantity", "updated_at"])
    messages.success(request, f"Added '{product.title}' to your cart.")
    return redirect("orders:cart_detail")


@require_POST
def cart_update_view(request, item_id: int):
    """Update quantity or remove a cart item with stock validation."""
    cart = get_or_create_cart(request)
    item = get_object_or_404(CartItem, id=item_id, cart=cart)
    try:
        qty = int(request.POST.get("quantity", 1))
    except ValueError:
        qty = 1
    if qty <= 0:
        item.delete()
        messages.info(request, "Item removed from cart.")
        return redirect("orders:cart_detail")

    inv = Inventory.objects.filter(product=item.product, variant=item.variant).first()
    avail = inv.available_stock if inv else 0
    if avail <= 0:
        item.delete()
        messages.warning(request, f"'{item.product.title}' is no longer available and was removed.")
        return redirect("orders:cart_detail")
    if qty > avail:
        qty = avail
        messages.warning(request, f"Quantity adjusted to maximum available stock ({avail}).")

    item.quantity = qty
    # Acknowledge current price if user updates cart
    current_price, _ = resolve_unit_price(
        request.user if request.user.is_authenticated else None,
        item.product,
        item.variant,
    )
    item.unit_price_snapshot = current_price
    item.save(update_fields=["quantity", "unit_price_snapshot", "updated_at"])
    return redirect("orders:cart_detail")


@require_POST
def cart_remove_view(request, item_id: int):
    """Remove an item from the current cart."""
    cart = get_or_create_cart(request)
    item = get_object_or_404(CartItem, id=item_id, cart=cart)
    item.delete()
    messages.info(request, "Item removed from cart.")
    return redirect("orders:cart_detail")


@login_required
def wishlist_view(request):
    """View saved wishlist items and any price drops since added."""
    items = list(
        WishlistItem.objects.filter(user=request.user)
        .select_related("product", "product__seller", "product__category")
        .prefetch_related("product__images", "product__inventory_records", "product__price_history")
    )
    enrich_products([w.product for w in items])
    return render(
        request, "orders/wishlist.html", {"wishlist_items": items, "active_nav": "profile"}
    )


@login_required
@require_POST
def wishlist_toggle_view(request, product_id: int):
    """Toggle a product in the authenticated user's wishlist."""
    product = get_object_or_404(Product, id=product_id, status=Product.Status.PUBLISHED)
    existing = WishlistItem.objects.filter(user=request.user, product=product).first()
    if existing:
        existing.delete()
        messages.info(request, f"Removed '{product.title}' from wishlist.")
    else:
        WishlistItem.objects.create(
            user=request.user,
            product=product,
            price_when_added=product.price,
        )
        messages.success(request, f"Saved '{product.title}' to wishlist.")
    return redirect(request.META.get("HTTP_REFERER") or "catalog:product_detail", slug=product.slug)


def compare_view(request):
    """Side-by-side comparison of selected products."""
    compare_ids = request.session.get("compare_ids", [])
    products = enrich_products(published_products_qs().filter(id__in=compare_ids))
    attribute_keys = sorted({k for p in products for k in (p.attributes or {})})
    return render(
        request,
        "orders/compare.html",
        {"products": products, "attribute_keys": attribute_keys, "active_nav": "shop"},
    )


@require_POST
def compare_toggle_view(request, product_id: int):
    """Add or remove a product from the session comparison list (max 4)."""
    compare_ids = list(request.session.get("compare_ids", []))
    if product_id in compare_ids:
        compare_ids.remove(product_id)
        messages.info(request, "Removed from comparison.")
    else:
        if len(compare_ids) >= 4:
            compare_ids.pop(0)
        compare_ids.append(product_id)
        messages.success(request, "Added to product comparison.")
    request.session["compare_ids"] = compare_ids
    return redirect(request.META.get("HTTP_REFERER") or "orders:compare")


@login_required
def checkout_view(request):
    """Checkout page and atomic order creation with price-change confirmation."""
    cart = get_or_create_cart(request)
    addresses = list(request.user.addresses.all())
    coupon_code = (request.POST.get("coupon_code") or request.GET.get("coupon") or "").strip()
    delivery_method = (request.POST.get("delivery_method") or Shipment.Method.COURIER).strip()
    if delivery_method not in {Shipment.Method.COURIER, Shipment.Method.CAMPUS_HANDOVER}:
        delivery_method = Shipment.Method.COURIER

    summary = evaluate_cart_summary(
        cart,
        user=request.user,
        coupon_code=coupon_code,
        delivery_method=delivery_method,
    )
    if not summary["items"]:
        messages.info(request, "Add items to your cart before checking out.")
        return redirect("orders:cart_detail")

    if request.method == "POST":
        if summary["has_blocking_issue"]:
            messages.error(
                request, "One or more items in your cart are unavailable or exceed stock."
            )
            return redirect("orders:cart_detail")

        address_id = request.POST.get("address_id")
        if address_id:
            addr = get_object_or_404(Address, id=address_id, user=request.user)
            shipping_address = {
                "recipient_name": addr.recipient_name,
                "phone": addr.phone,
                "line1": addr.line1,
                "line2": addr.line2,
                "city": addr.city,
                "postal_code": addr.postal_code,
                "country": addr.country,
                "campus_zone": addr.campus_zone,
            }
        else:
            recipient_name = (request.POST.get("recipient_name") or "").strip()
            phone = (request.POST.get("phone") or "").strip()
            line1 = (request.POST.get("line1") or "").strip()
            city = (request.POST.get("city") or "").strip()
            if not (recipient_name and phone and line1 and city):
                messages.error(
                    request, "Please select a saved address or complete shipping details."
                )
                return render(
                    request,
                    "orders/checkout.html",
                    {
                        "summary": summary,
                        "addresses": addresses,
                        "coupon_code": coupon_code,
                        "delivery_method": delivery_method,
                        "idempotency_key": request.POST.get("idempotency_key") or uuid.uuid4().hex,
                    },
                )
            shipping_address = {
                "recipient_name": recipient_name,
                "phone": phone,
                "line1": line1,
                "line2": (request.POST.get("line2") or "").strip(),
                "city": city,
                "postal_code": (request.POST.get("postal_code") or "").strip(),
                "country": "Bangladesh",
                "campus_zone": (request.POST.get("campus_zone") or "").strip(),
            }

        expected_total = None
        if request.POST.get("expected_total"):
            try:
                expected_total = Decimal(request.POST["expected_total"])
            except InvalidOperation:
                expected_total = None

        confirm_price_change = request.POST.get("confirm_price_change") == "1"
        if summary["has_price_change"] and not confirm_price_change:
            messages.warning(
                request,
                "Prices in your cart changed. Please review the updated total and confirm checkout.",
            )
            return render(
                request,
                "orders/checkout.html",
                {
                    "summary": summary,
                    "addresses": addresses,
                    "coupon_code": coupon_code,
                    "delivery_method": delivery_method,
                    "idempotency_key": uuid.uuid4().hex,
                    "require_price_confirm": True,
                },
            )

        idem_key = (request.POST.get("idempotency_key") or "").strip() or uuid.uuid4().hex
        try:
            order = create_checkout_order(
                user=request.user,
                cart=cart,
                shipping_address=shipping_address,
                delivery_method=delivery_method,
                coupon_code=coupon_code,
                idempotency_key=idem_key,
                expected_total=None if confirm_price_change else expected_total,
                provider=get_payment_provider(),
            )
        except ValidationError as exc:
            messages.error(request, exc.message if hasattr(exc, "message") else str(exc))
            return redirect("orders:checkout")

        return redirect("orders:payment_gateway", order_number=order.order_number)

    return render(
        request,
        "orders/checkout.html",
        {
            "summary": summary,
            "addresses": addresses,
            "coupon_code": coupon_code,
            "delivery_method": delivery_method,
            "idempotency_key": uuid.uuid4().hex,
            "require_price_confirm": summary["has_price_change"],
            "active_nav": "cart",
        },
    )


@login_required
def payment_gateway_view(request, order_number: str):
    """Payment handoff page generating signed provider test callback tokens."""
    order = get_object_or_404(Order, order_number=order_number, buyer=request.user)
    provider = get_payment_provider()
    event_id_ok = f"evt_{uuid.uuid4().hex[:16]}"
    event_id_fail = f"evt_{uuid.uuid4().hex[:16]}"

    if request.method == "POST":
        outcome = request.POST.get("outcome", "succeeded")
        event_id = request.POST.get("event_id") or f"evt_{uuid.uuid4().hex[:16]}"
        sig = request.POST.get("signature") or ""
        payload = {
            "event_id": event_id,
            "order_number": order.order_number,
            "status": outcome,
            "signature": sig,
        }
        if not verify_provider_callback(provider, payload, request.headers):
            messages.error(request, "Invalid payment verification signature.")
            return redirect("orders:payment_gateway", order_number=order.order_number)
        ok, msg = process_payment_webhook(
            provider=provider,
            provider_event_id=event_id,
            event_type=f"payment.{outcome}",
            order_number=order.order_number,
            status_str=outcome,
            raw_payload=payload,
        )
        if outcome == "succeeded" and ok:
            messages.success(request, msg)
            return redirect("orders:order_list")
        messages.warning(request, msg)
        return redirect("orders:order_list")

    return render(
        request,
        "orders/payment_gateway.html",
        {
            "order": order,
            "provider": provider,
            "event_id_ok": event_id_ok,
            "sig_ok": sign_mock_webhook(event_id_ok, order.order_number, "succeeded"),
            "event_id_fail": event_id_fail,
            "sig_fail": sign_mock_webhook(event_id_fail, order.order_number, "failed"),
        },
    )


@csrf_exempt
@require_POST
def payment_webhook_view(request, provider: str):
    """Trusted server-side payment webhook endpoint with signature & event-ID deduplication."""
    try:
        data = json.loads(request.body.decode("utf-8")) if request.body else request.POST.dict()
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON payload"}, status=400)

    if not verify_provider_callback(provider, data, request.headers):
        return JsonResponse({"error": "Invalid webhook signature"}, status=403)

    event_id = str(data.get("event_id") or "")
    order_number = str(data.get("order_number") or "")
    status_str = str(data.get("status") or "")
    if not (event_id and order_number and status_str):
        return JsonResponse({"error": "Missing required event fields"}, status=400)

    ok, msg = process_payment_webhook(
        provider=provider,
        provider_event_id=event_id,
        event_type=str(data.get("event_type") or f"payment.{status_str}"),
        order_number=order_number,
        status_str=status_str,
        raw_payload=data,
    )
    return JsonResponse({"ok": ok, "message": msg}, status=200 if ok else 404)


@login_required
def order_list_view(request):
    """Customer's own order history across split seller sub-orders."""
    orders = (
        Order.objects.filter(buyer=request.user)
        .prefetch_related("seller_orders", "seller_orders__items", "seller_orders__seller")
        .order_by("-created_at")
    )
    return render(request, "orders/order_list.html", {"orders": orders, "active_nav": "orders"})


@login_required
def order_detail_view(request, sub_order_number: str):
    """Customer detail view for one SellerOrder including tracking, handover code, and refunds."""
    sub_order = get_object_or_404(
        SellerOrder.objects.select_related("order", "seller", "handover_code").prefetch_related(
            "items", "items__relisted_products", "shipments", "status_history", "refund_requests"
        ),
        sub_order_number=sub_order_number,
    )
    if sub_order.order.buyer_id != request.user.id:
        raise PermissionDenied("You can only view your own orders.")

    issued_code = request.session.pop(f"handover_code_{sub_order.id}", None)
    shipment = sub_order.shipments.first()
    can_generate_handover = (
        shipment
        and shipment.delivery_method == Shipment.Method.CAMPUS_HANDOVER
        and sub_order.status
        in {SellerOrder.Status.CONFIRMED, SellerOrder.Status.PROCESSING, SellerOrder.Status.SHIPPED}
        and sub_order.order.payment_status == Order.PaymentStatus.PAID
    )

    return render(
        request,
        "orders/order_detail.html",
        {
            "sub_order": sub_order,
            "shipment": shipment,
            "issued_code": issued_code,
            "can_generate_handover": can_generate_handover,
            "active_nav": "orders",
        },
    )


@login_required
@require_POST
def customer_generate_handover_view(request, sub_order_number: str):
    """Generate/refresh a 6-digit one-time handover code for campus/in-person delivery."""
    sub_order = get_object_or_404(
        SellerOrder.objects.select_related("order"), sub_order_number=sub_order_number
    )
    if sub_order.order.buyer_id != request.user.id:
        raise PermissionDenied("Only the buyer can request a handover code.")
    raw_code = issue_handover_code(sub_order)
    request.session[f"handover_code_{sub_order.id}"] = raw_code
    messages.success(
        request,
        "One-time handover code generated. Share it with the seller only upon item receipt.",
    )
    return redirect("orders:order_detail", sub_order_number=sub_order.sub_order_number)


@login_required
@require_POST
def customer_cancel_suborder_view(request, sub_order_number: str):
    """Allow customer to cancel an eligible unshipped sub-order."""
    sub_order = get_object_or_404(
        SellerOrder.objects.select_related("order"), sub_order_number=sub_order_number
    )
    if sub_order.order.buyer_id != request.user.id:
        raise PermissionDenied("Only the buyer can cancel this order.")
    try:
        cancel_seller_suborder(sub_order, actor=request.user, reason="Cancelled by customer")
        messages.success(request, f"Sub-order {sub_order.sub_order_number} cancelled.")
    except ValidationError as exc:
        messages.error(request, exc.message if hasattr(exc, "message") else str(exc))
    return redirect("orders:order_detail", sub_order_number=sub_order.sub_order_number)


@login_required
@require_POST
def customer_refund_request_view(request, sub_order_number: str):
    """Allow customer to submit a refund/dispute request on a paid/delivered sub-order."""
    sub_order = get_object_or_404(
        SellerOrder.objects.select_related("order"), sub_order_number=sub_order_number
    )
    if sub_order.order.buyer_id != request.user.id:
        raise PermissionDenied("Not your order.")
    reason = (request.POST.get("reason") or "").strip()
    if not reason:
        messages.error(request, "Please describe the reason for your refund request.")
        return redirect("orders:order_detail", sub_order_number=sub_order.sub_order_number)

    RefundRequest.objects.create(
        seller_order=sub_order,
        requester=request.user,
        reason=reason,
        requested_amount=sub_order.net_payable_amount,
        status=RefundRequest.Status.REQUESTED,
    )
    messages.success(request, "Refund request submitted for administrator review.")
    return redirect("orders:order_detail", sub_order_number=sub_order.sub_order_number)


@login_required
def relist_order_item_view(request, item_id: int):
    """'Sell it again' — relist a delivered OrderItem as Second-Hand (max 1 active relisting per unit)."""
    order_item = get_object_or_404(
        OrderItem.objects.select_related(
            "seller_order", "seller_order__order", "product", "product__category"
        ),
        id=item_id,
    )
    if order_item.seller_order.order.buyer_id != request.user.id:
        raise PermissionDenied("You can only relist items you purchased.")
    if order_item.seller_order.status != SellerOrder.Status.DELIVERED:
        messages.error(request, "Only delivered items can be relisted.")
        return redirect(
            "orders:order_detail", sub_order_number=order_item.seller_order.sub_order_number
        )

    active_relistings = (
        Product.objects.filter(
            relisted_from_order_item=order_item,
        )
        .exclude(status=Product.Status.ARCHIVED)
        .count()
    )
    if active_relistings >= order_item.quantity:
        messages.error(
            request, "Active relisting limit reached (1 active relisting per purchased unit)."
        )
        return redirect(
            "orders:order_detail", sub_order_number=order_item.seller_order.sub_order_number
        )

    seller = getattr(request.user, "seller_profile", None)
    if not seller or not seller.is_approved:
        messages.error(request, "An approved Seller profile is required to publish a relisting.")
        return redirect("accounts:register_seller")

    if request.method == "POST":
        title = (request.POST.get("title") or order_item.product_title_snapshot).strip()
        description = (request.POST.get("description") or "").strip()
        try:
            price = Decimal(request.POST.get("price", "0"))
            if price <= 0:
                raise InvalidOperation()
        except InvalidOperation:
            messages.error(request, "Please enter a valid positive relisting price.")
            return redirect("orders:relist_order_item", item_id=order_item.id)

        image = request.FILES.get("image")
        if image:
            try:
                validate_uploaded_image(image)
            except ValidationError as exc:
                messages.error(request, exc.message)
                return redirect("orders:relist_order_item", item_id=order_item.id)

        with transaction.atomic():
            base_slug = slugify(title)[:180] or "relisted-item"
            slug = f"{base_slug}-{uuid.uuid4().hex[:6]}"
            category = order_item.product.category if order_item.product else None
            if not category:
                messages.error(request, "Original category unavailable.")
                return redirect("orders:order_list")

            new_product = Product.objects.create(
                seller=seller,
                category=category,
                title=title,
                slug=slug,
                description=description or "Pre-owned item originally bought on BDeal.",
                price=price,
                status=Product.Status.PUBLISHED,
                is_normal=True,
                is_student=False,
                is_secondhand=True,
                relisted_from_order_item=order_item,
            )
            Inventory.objects.create(product=new_product, stock=1)
            ProductPriceHistory.objects.create(
                product=new_product,
                new_price=price,
                changed_by=request.user,
                reason="Initial second-hand relisting",
            )
            if image:
                image.name = safe_upload_filename(image.name)
                ProductImage.objects.create(product=new_product, image=image, is_primary=True)

        messages.success(request, "Item relisted in Second-Hand Marketplace ('Bought on BDeal').")
        return redirect("catalog:product_detail", slug=new_product.slug)

    return render(
        request,
        "orders/relist_item.html",
        {
            "order_item": order_item,
            "prefill_title": order_item.product_title_snapshot,
            "prefill_description": order_item.product.description if order_item.product else "",
        },
    )


@require_approved_seller
def seller_order_list_view(request):
    """Seller view of sub-orders belonging strictly to the signed-in seller."""
    seller = request.user.seller_profile
    sub_orders = (
        SellerOrder.objects.filter(seller=seller)
        .select_related("order", "order__buyer")
        .prefetch_related("items", "shipments")
        .order_by("-created_at")
    )
    return render(
        request,
        "orders/seller_order_list.html",
        {"sub_orders": sub_orders, "seller": seller, "seller_nav": "orders", "active_nav": "seller"},
    )


@require_approved_seller
def seller_order_detail_view(request, sub_order_number: str):
    """Seller management view for a single sub-order (transitions, tracking, handover verification)."""
    seller = request.user.seller_profile
    sub_order = get_object_or_404(
        SellerOrder.objects.select_related(
            "order", "order__buyer", "handover_code"
        ).prefetch_related("items", "shipments", "status_history"),
        sub_order_number=sub_order_number,
    )
    if sub_order.seller_id != seller.id:
        raise PermissionDenied("You can only manage orders for your own store.")

    shipment = sub_order.shipments.first()
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "verify_handover":
            ok, msg = verify_handover_code(
                sub_order,
                request.POST.get("handover_code", ""),
                actor=request.user,
            )
            if ok:
                messages.success(request, msg)
            else:
                messages.error(request, msg)
            return redirect(
                "orders:seller_order_detail", sub_order_number=sub_order.sub_order_number
            )

        if action == "cancel":
            try:
                cancel_seller_suborder(sub_order, actor=request.user, reason="Cancelled by seller")
                messages.info(request, "Sub-order cancelled and buyer refunded.")
            except ValidationError as exc:
                messages.error(request, exc.message)
            return redirect(
                "orders:seller_order_detail", sub_order_number=sub_order.sub_order_number
            )

        if action == "transition":
            next_status = request.POST.get("next_status")
            allowed_transitions = {
                SellerOrder.Status.PENDING: {SellerOrder.Status.CONFIRMED},
                SellerOrder.Status.CONFIRMED: {
                    SellerOrder.Status.PROCESSING,
                    SellerOrder.Status.SHIPPED,
                },
                SellerOrder.Status.PROCESSING: {SellerOrder.Status.SHIPPED},
                SellerOrder.Status.SHIPPED: {SellerOrder.Status.DELIVERED},
            }
            if next_status not in allowed_transitions.get(sub_order.status, set()):
                messages.error(
                    request, f"Invalid status transition from {sub_order.status} to {next_status}."
                )
                return redirect(
                    "orders:seller_order_detail", sub_order_number=sub_order.sub_order_number
                )

            now = timezone.now()
            prev = sub_order.status
            sub_order.status = next_status
            if next_status == SellerOrder.Status.CONFIRMED and not sub_order.confirmed_at:
                sub_order.confirmed_at = now
            elif next_status == SellerOrder.Status.SHIPPED:
                sub_order.shipped_at = now
                if shipment:
                    shipment.carrier = (request.POST.get("carrier") or shipment.carrier).strip()
                    shipment.tracking_number = (
                        request.POST.get("tracking_number") or shipment.tracking_number
                    ).strip()
                    shipment.shipped_at = now
                    shipment.save()
            elif next_status == SellerOrder.Status.DELIVERED:
                sub_order.delivered_at = now
                if shipment:
                    shipment.delivered_at = now
                    shipment.save()
                if hasattr(sub_order, "commission"):
                    sub_order.commission.status = SellerCommission.Status.SETTLED
                    sub_order.commission.save(update_fields=["status", "updated_at"])

            sub_order.save()
            OrderStatusHistory.objects.create(
                seller_order=sub_order,
                from_status=prev,
                to_status=next_status,
                changed_by=request.user,
                note=(request.POST.get("note") or f"Updated by seller to {next_status}").strip(),
            )
            Notification.objects.create(
                user=sub_order.order.buyer,
                kind=Notification.Kind.ORDER_UPDATE,
                title=f"Order {sub_order.sub_order_number} is now {next_status}",
                body=f"Seller {seller.store_name} updated your order status.",
                link_url=f"/orders/{sub_order.sub_order_number}/",
            )
            messages.success(request, f"Order status updated to {next_status}.")
            return redirect(
                "orders:seller_order_detail", sub_order_number=sub_order.sub_order_number
            )

    return render(
        request,
        "orders/seller_order_detail.html",
        {
            "sub_order": sub_order,
            "shipment": shipment,
            "seller": seller,
            "seller_nav": "orders",
            "active_nav": "seller",
        },
    )


@login_required
@require_POST
@rate_limit("submit_review", limit=10, window_seconds=300)
def submit_review_view(request, slug: str):
    """Submit a purchase-verified review (1 per delivered OrderItem); flag suspicious linked activity."""
    product = get_object_or_404(Product, slug=slug)
    order_item_id = request.POST.get("order_item_id")
    order_item = get_object_or_404(
        OrderItem.objects.select_related("seller_order", "seller_order__order", "product"),
        id=order_item_id,
        product=product,
    )
    if order_item.seller_order.order.buyer_id != request.user.id:
        raise PermissionDenied("You can only review products you purchased.")
    if order_item.seller_order.status != SellerOrder.Status.DELIVERED:
        messages.error(request, "You can submit a review only after delivery.")
        return redirect("catalog:product_detail", slug=product.slug)
    if hasattr(order_item, "review"):
        messages.error(request, "You have already submitted a review for this delivered item.")
        return redirect("catalog:product_detail", slug=product.slug)
    if product.seller.user_id == request.user.id:
        raise PermissionDenied("Sellers cannot review their own products.")

    try:
        rating = int(request.POST.get("rating", 5))
    except ValueError:
        rating = 5
    if not 1 <= rating <= 5:
        messages.error(request, "Rating must be between 1 and 5.")
        return redirect("catalog:product_detail", slug=product.slug)

    comment = (request.POST.get("comment") or "").strip()
    if not comment:
        messages.error(request, "Review comment is required.")
        return redirect("catalog:product_detail", slug=product.slug)

    Review.objects.create(
        product=product,
        order_item=order_item,
        author=request.user,
        rating=rating,
        title=(request.POST.get("title") or "").strip(),
        comment=comment,
    )
    recalculate_product_rating(product)

    # Flag potential linked-account review abuse for admin review (no automatic bans)
    seller_user = product.seller.user
    if request.user.email.split("@")[-1] == seller_user.email.split("@")[
        -1
    ] and request.user.email.split("@")[-1] not in {
        "gmail.com",
        "yahoo.com",
        "outlook.com",
        "bdeal.test",
    }:
        request.user.flagged_for_review = True
        request.user.flag_reason = "Shared custom email domain with reviewed seller"
        request.user.save(update_fields=["flagged_for_review", "flag_reason", "updated_at"])
        record_audit_log(
            actor=request.user,
            action="review.linked_account_flagged",
            target_type="User",
            target_id=request.user.id,
            metadata={"seller_id": product.seller_id, "product_id": product.id},
            request=request,
        )

    messages.success(request, "Thank you! Your verified review has been posted.")
    return redirect("catalog:product_detail", slug=product.slug)
