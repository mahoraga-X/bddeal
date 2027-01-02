"""Transactional services for cart, stock reservations, checkout, payments, handover, and reviews."""

import secrets
import uuid
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Avg, Count, Q
from django.utils import timezone

from apps.accounts.models import SellerProfile
from apps.catalog.models import Inventory, Product
from apps.catalog.services import get_active_flash_prices
from apps.core.security import record_audit_log
from apps.messaging.models import Notification, PriceOffer
from apps.orders.models import (
    Cart,
    CartItem,
    Coupon,
    CouponUsage,
    HandoverCode,
    Order,
    OrderItem,
    OrderStatusHistory,
    Payment,
    PaymentEvent,
    RefundRequest,
    Review,
    SellerCommission,
    SellerOrder,
    Shipment,
    StockReservation,
)

SHIPPING_FLAT_COURIER = Decimal("60.00")


def _q2(value: Decimal) -> Decimal:
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def get_or_create_cart(request) -> Cart:
    """Return persistent Cart for signed-in user or session Cart for guest."""
    if request.user.is_authenticated:
        cart, _ = Cart.objects.get_or_create(user=request.user)
        return cart
    if not request.session.session_key:
        request.session.create()
    cart, _ = Cart.objects.get_or_create(session_key=request.session.session_key)
    return cart


@transaction.atomic
def merge_guest_cart_into_user(old_session_key: str | None, user) -> None:
    """Merge guest session cart items into authenticated user's cart on login."""
    if not old_session_key or not user or not user.is_authenticated:
        return
    guest_cart = Cart.objects.filter(session_key=old_session_key, user__isnull=True).first()
    if not guest_cart:
        return
    user_cart, _ = Cart.objects.get_or_create(user=user)
    for g_item in guest_cart.items.select_related("product", "variant"):
        if g_item.product.seller.user_id == user.id:
            continue
        if g_item.product.status != Product.Status.PUBLISHED:
            continue
        inv = Inventory.objects.filter(product=g_item.product, variant=g_item.variant).first()
        avail = inv.available_stock if inv else 0
        if avail <= 0:
            continue
        existing = CartItem.objects.filter(
            cart=user_cart,
            product=g_item.product,
            variant=g_item.variant,
        ).first()
        if existing:
            existing.quantity = min(avail, existing.quantity + g_item.quantity)
            existing.save(update_fields=["quantity", "updated_at"])
        else:
            CartItem.objects.create(
                cart=user_cart,
                product=g_item.product,
                variant=g_item.variant,
                quantity=min(avail, g_item.quantity),
                unit_price_snapshot=g_item.unit_price_snapshot,
            )
    guest_cart.delete()


def get_buyer_accepted_offer(user, product: Product) -> PriceOffer | None:
    """Return unexpired accepted second-hand PriceOffer held for buyer, if any."""
    if not user or not getattr(user, "is_authenticated", False):
        return None
    now = timezone.now()
    return (
        PriceOffer.objects.filter(
            buyer=user,
            product=product,
            status=PriceOffer.Status.ACCEPTED,
        )
        .filter(Q(accepted_expires_at__isnull=True) | Q(accepted_expires_at__gt=now))
        .order_by("-accepted_expires_at")
        .first()
    )


def resolve_unit_price(
    user, product: Product, variant=None, flash_map=None
) -> tuple[Decimal, PriceOffer | None]:
    """Resolve authoritative server unit price (flash sale, accepted 24h offer, or product/variant price)."""
    base_price = (
        variant.price_override
        if (variant and variant.price_override is not None)
        else product.price
    )
    if flash_map is None:
        flash_map = get_active_flash_prices([product.id])
    flash_price = flash_map.get(product.id)
    effective = (
        flash_price if (flash_price is not None and flash_price < base_price) else base_price
    )

    accepted_offer = None
    if product.is_secondhand:
        offer = get_buyer_accepted_offer(user, product)
        if offer and offer.offered_price < effective:
            effective = offer.offered_price
            accepted_offer = offer
    return _q2(effective), accepted_offer


def evaluate_cart_summary(
    cart: Cart, user=None, coupon_code: str = "", delivery_method: str = "courier"
) -> dict:
    """Calculate authoritative cart summary, flagging price changes, stock issues, and coupons."""
    release_expired_reservations()
    items = list(
        cart.items.select_related("product", "product__seller", "variant").prefetch_related(
            "product__images"
        )
    )
    flash_map = get_active_flash_prices([item.product_id for item in items])
    evaluated_items = []
    subtotal = Decimal("0.00")
    has_price_change = False
    has_blocking_issue = False
    seller_ids = set()

    for item in items:
        product = item.product
        inv = Inventory.objects.filter(product=product, variant=item.variant).first()
        avail = inv.available_stock if inv else 0
        is_available = (
            product.status == Product.Status.PUBLISHED
            and product.seller.verification_status == SellerProfile.VerificationStatus.APPROVED
            and avail >= item.quantity
        )
        if not is_available:
            has_blocking_issue = True

        current_price, accepted_offer = resolve_unit_price(user, product, item.variant, flash_map)
        price_changed = current_price != item.unit_price_snapshot
        if price_changed:
            has_price_change = True

        line_total = _q2(current_price * item.quantity)
        subtotal += line_total
        seller_ids.add(product.seller_id)

        imgs = list(product.images.all())
        evaluated_items.append(
            {
                "item": item,
                "product": product,
                "variant": item.variant,
                "current_price": current_price,
                "snapshot_price": item.unit_price_snapshot,
                "price_changed": price_changed,
                "accepted_offer": accepted_offer,
                "available_stock": avail,
                "is_available": is_available,
                "line_total": line_total,
                "image_url": imgs[0].image.url if imgs else "",
            }
        )

    discount_amount = Decimal("0.00")
    applied_coupon = None
    coupon_error = ""
    if coupon_code:
        applied_coupon, discount_amount, coupon_error = validate_coupon_for_subtotal(
            coupon_code,
            subtotal,
            user=user,
        )

    shipping_amount = (
        Decimal("0.00")
        if (delivery_method == Shipment.Method.CAMPUS_HANDOVER or not seller_ids)
        else _q2(SHIPPING_FLAT_COURIER * len(seller_ids))
    )
    total = max(Decimal("0.00"), _q2(subtotal - discount_amount + shipping_amount))

    return {
        "items": evaluated_items,
        "subtotal": _q2(subtotal),
        "discount": _q2(discount_amount),
        "shipping": shipping_amount,
        "total": total,
        "has_price_change": has_price_change,
        "has_blocking_issue": has_blocking_issue,
        "coupon": applied_coupon,
        "coupon_error": coupon_error,
        "seller_count": len(seller_ids),
    }


def validate_coupon_for_subtotal(
    code: str, subtotal: Decimal, user=None
) -> tuple[Coupon | None, Decimal, str]:
    """Validate coupon eligibility and compute discount server-side."""
    code = (code or "").strip().upper()
    if not code:
        return None, Decimal("0.00"), ""
    now = timezone.now()
    coupon = Coupon.objects.filter(code__iexact=code, is_active=True).first()
    if not coupon:
        return None, Decimal("0.00"), "Coupon code not found or inactive."
    if coupon.starts_at > now or coupon.expires_at < now:
        return None, Decimal("0.00"), "Coupon is outside its valid date window."
    if subtotal < coupon.min_order_amount:
        return None, Decimal("0.00"), f"Minimum order amount is ৳{coupon.min_order_amount:,.2f}."
    if coupon.usage_limit is not None and coupon.used_count >= coupon.usage_limit:
        return None, Decimal("0.00"), "Coupon usage limit has been reached."
    if user and getattr(user, "is_authenticated", False):
        user_uses = CouponUsage.objects.filter(coupon=coupon, user=user).count()
        if user_uses >= coupon.per_user_limit:
            return (
                None,
                Decimal("0.00"),
                "You have already reached the usage limit for this coupon.",
            )

    if coupon.discount_type == Coupon.DiscountType.PERCENT:
        discount = _q2(subtotal * (coupon.discount_value / Decimal("100")))
        if coupon.max_discount_amount is not None:
            discount = min(discount, coupon.max_discount_amount)
    else:
        discount = min(subtotal, coupon.discount_value)
    return coupon, _q2(discount), ""


@transaction.atomic
def release_expired_reservations() -> int:
    """Release expired stock reservations back to available inventory."""
    now = timezone.now()
    expired = list(
        StockReservation.objects.select_for_update()
        .filter(status=StockReservation.Status.ACTIVE, expires_at__lte=now)
        .select_related("inventory")
    )
    count = 0
    for res in expired:
        inv = Inventory.objects.select_for_update().get(id=res.inventory_id)
        inv.reserved_stock = max(0, inv.reserved_stock - res.quantity)
        inv.save(update_fields=["reserved_stock", "updated_at"])
        res.status = StockReservation.Status.EXPIRED
        res.save(update_fields=["status", "updated_at"])
        count += 1
    return count


@transaction.atomic
def create_checkout_order(
    user,
    cart: Cart,
    shipping_address: dict,
    delivery_method: str = Shipment.Method.COURIER,
    coupon_code: str = "",
    idempotency_key: str | None = None,
    expected_total: Decimal | None = None,
    provider: str = "mock",
) -> Order:
    """Atomically reserve inventory, split seller sub-orders, and create a pending checkout Order."""
    release_expired_reservations()
    idem_key = idempotency_key or uuid.uuid4().hex
    existing_order = Order.objects.filter(idempotency_key=idem_key).first()
    if existing_order:
        return existing_order

    cart_items = list(
        cart.items.select_related("product", "product__seller", "variant").prefetch_related(
            "product__images"
        )
    )
    if not cart_items:
        raise ValidationError("Your cart is empty.")

    # Block self-buying
    for ci in cart_items:
        if ci.product.seller.user_id == user.id:
            raise ValidationError(f"You cannot purchase your own listing ('{ci.product.title}').")

    # Lock inventory rows in deterministic order to avoid deadlocks
    inv_map: dict[tuple[int, int | None], Inventory] = {}
    inv_targets = sorted(
        {(ci.product_id, ci.variant_id) for ci in cart_items},
        key=lambda pair: (pair[0], pair[1] or 0),
    )
    for prod_id, var_id in inv_targets:
        inv = (
            Inventory.objects.select_for_update()
            .filter(product_id=prod_id, variant_id=var_id)
            .first()
        )
        if not inv:
            raise ValidationError("Inventory record missing for one or more items.")
        inv_map[(prod_id, var_id)] = inv

    flash_map = get_active_flash_prices([ci.product_id for ci in cart_items])
    grouped_by_seller: dict[int, list[dict]] = {}
    subtotal = Decimal("0.00")

    for ci in cart_items:
        product = ci.product
        if product.status != Product.Status.PUBLISHED:
            raise ValidationError(f"'{product.title}' is no longer available.")
        if product.seller.verification_status != SellerProfile.VerificationStatus.APPROVED:
            raise ValidationError(f"Seller '{product.seller.store_name}' is currently unavailable.")

        inv = inv_map[(ci.product_id, ci.variant_id)]
        if inv.available_stock < ci.quantity:
            raise ValidationError(
                f"'{product.title}' is Reserved or Sold out (requested {ci.quantity}, available {inv.available_stock})."
            )

        unit_price, accepted_offer = resolve_unit_price(user, product, ci.variant, flash_map)
        line_total = _q2(unit_price * ci.quantity)
        subtotal += line_total

        imgs = list(product.images.all())
        grouped_by_seller.setdefault(product.seller_id, []).append(
            {
                "cart_item": ci,
                "product": product,
                "variant": ci.variant,
                "inventory": inv,
                "unit_price": unit_price,
                "line_total": line_total,
                "accepted_offer": accepted_offer,
                "image_url": imgs[0].image.url if imgs else "",
            }
        )

    coupon, discount_amount, coupon_error = validate_coupon_for_subtotal(
        coupon_code, subtotal, user=user
    )
    if coupon_code and coupon_error:
        raise ValidationError(coupon_error)

    shipping_per_seller = (
        Decimal("0.00")
        if delivery_method == Shipment.Method.CAMPUS_HANDOVER
        else SHIPPING_FLAT_COURIER
    )
    total_shipping = _q2(shipping_per_seller * len(grouped_by_seller))
    total_amount = max(Decimal("0.00"), _q2(subtotal - discount_amount + total_shipping))

    if expected_total is not None and _q2(expected_total) != total_amount:
        raise ValidationError(
            f"Cart total changed from ৳{expected_total:,.2f} to ৳{total_amount:,.2f}. Please review and confirm."
        )

    order_number = f"BD-{timezone.now():%Y%m%d}-{uuid.uuid4().hex[:6].upper()}"
    order = Order.objects.create(
        order_number=order_number,
        buyer=user,
        idempotency_key=idem_key,
        payment_status=Order.PaymentStatus.PENDING,
        subtotal_amount=_q2(subtotal),
        discount_amount=_q2(discount_amount),
        shipping_amount=total_shipping,
        total_amount=total_amount,
        currency=settings.BDEAL_CONFIG.get("DEFAULT_CURRENCY", "BDT"),
        coupon=coupon,
        shipping_address_snapshot=shipping_address,
    )

    if coupon:
        CouponUsage.objects.create(
            coupon=coupon,
            user=user,
            order=order,
            discount_applied=discount_amount,
        )
        coupon.used_count += 1
        coupon.save(update_fields=["used_count", "updated_at"])

    # Allocate discount proportionally across seller sub-orders
    remaining_discount = discount_amount
    seller_ids = list(grouped_by_seller.keys())
    default_comm_rate = Decimal(str(settings.BDEAL_CONFIG.get("DEFAULT_COMMISSION_RATE", "10.00")))
    reserve_minutes = int(settings.BDEAL_CONFIG.get("RESERVATION_EXPIRY_MINUTES", 15))
    expires_at = timezone.now() + timedelta(minutes=reserve_minutes)

    for idx, seller_id in enumerate(seller_ids):
        lines = grouped_by_seller[seller_id]
        seller = lines[0]["product"].seller
        sub_subtotal = sum((line["line_total"] for line in lines), Decimal("0.00"))
        if idx == len(seller_ids) - 1:
            sub_discount = remaining_discount
        else:
            ratio = (sub_subtotal / subtotal) if subtotal > 0 else Decimal("0")
            sub_discount = _q2(discount_amount * ratio)
            remaining_discount -= sub_discount

        net_payable = max(Decimal("0.00"), _q2(sub_subtotal - sub_discount + shipping_per_seller))
        sub_order = SellerOrder.objects.create(
            order=order,
            seller=seller,
            sub_order_number=f"{order_number}-S{idx + 1}",
            status=SellerOrder.Status.PENDING,
            subtotal_amount=_q2(sub_subtotal),
            discount_share=_q2(sub_discount),
            shipping_amount=shipping_per_seller,
            net_payable_amount=net_payable,
        )
        OrderStatusHistory.objects.create(
            seller_order=sub_order,
            from_status="",
            to_status=SellerOrder.Status.PENDING,
            changed_by=user,
            note="Order created; awaiting payment verification.",
        )

        # Allocate discount per OrderItem for exact partial cancellation/refund calculations
        rem_item_disc = sub_discount
        for l_idx, line in enumerate(lines):
            if l_idx == len(lines) - 1:
                item_disc = rem_item_disc
            else:
                i_ratio = (line["line_total"] / sub_subtotal) if sub_subtotal > 0 else Decimal("0")
                item_disc = _q2(sub_discount * i_ratio)
                rem_item_disc -= item_disc

            OrderItem.objects.create(
                seller_order=sub_order,
                product=line["product"],
                variant=line["variant"],
                product_title_snapshot=line["product"].title,
                product_image_snapshot=line["image_url"],
                seller_name_snapshot=seller.store_name,
                unit_price=line["unit_price"],
                quantity=line["cart_item"].quantity,
                discount_allocated=_q2(item_disc),
                line_total=line["line_total"],
                is_secondhand_snapshot=line["product"].is_secondhand,
            )

            inv = line["inventory"]
            inv.reserved_stock += line["cart_item"].quantity
            inv.save(update_fields=["reserved_stock", "updated_at"])
            StockReservation.objects.create(
                order=order,
                inventory=inv,
                quantity=line["cart_item"].quantity,
                status=StockReservation.Status.ACTIVE,
                expires_at=expires_at,
            )

        Shipment.objects.create(
            seller_order=sub_order,
            delivery_method=delivery_method,
        )

        comm_rate = (
            seller.commission_rate if seller.commission_rate is not None else default_comm_rate
        )
        commissionable = max(Decimal("0.00"), _q2(sub_subtotal - sub_discount))
        comm_amount = _q2(commissionable * (comm_rate / Decimal("100")))
        SellerCommission.objects.create(
            seller_order=sub_order,
            seller=seller,
            commission_rate=comm_rate,
            gross_amount=commissionable,
            commission_amount=comm_amount,
            seller_payout_amount=_q2(commissionable - comm_amount),
            status=SellerCommission.Status.PENDING,
        )

    Payment.objects.create(
        order=order,
        provider=provider,
        amount=total_amount,
        currency=order.currency,
        status=Payment.Status.INITIATED,
    )
    return order


@transaction.atomic
def process_payment_webhook(
    provider: str,
    provider_event_id: str,
    event_type: str,
    order_number: str,
    status_str: str,
    raw_payload: dict | None = None,
) -> tuple[bool, str]:
    """Process verified payment event idempotently; handle late payments & stock exhaustion safely."""
    try:
        event = PaymentEvent.objects.create(
            provider=provider,
            provider_event_id=provider_event_id,
            event_type=event_type,
            payload=raw_payload or {},
        )
    except IntegrityError:
        return True, "Duplicate payment event ignored."

    order = Order.objects.select_for_update().filter(order_number=order_number).first()
    if not order:
        return False, "Order not found."

    payment = order.payments.order_by("-created_at").first()
    if payment:
        event.payment = payment
        event.save(update_fields=["payment"])

    if status_str in {"failed", "cancelled"}:
        if payment:
            payment.status = (
                Payment.Status.FAILED if status_str == "failed" else Payment.Status.CANCELLED
            )
            payment.save(update_fields=["status", "updated_at"])
        order.payment_status = Order.PaymentStatus.FAILED
        order.save(update_fields=["payment_status", "updated_at"])
        for res in order.stock_reservations.select_for_update().filter(
            status=StockReservation.Status.ACTIVE
        ):
            inv = Inventory.objects.select_for_update().get(id=res.inventory_id)
            inv.reserved_stock = max(0, inv.reserved_stock - res.quantity)
            inv.save(update_fields=["reserved_stock", "updated_at"])
            res.status = StockReservation.Status.RELEASED
            res.save(update_fields=["status", "updated_at"])
        return True, f"Payment marked {status_str}."

    if status_str != "succeeded":
        return True, "Non-terminal payment event recorded."

    now = timezone.now()
    reservations = list(
        order.stock_reservations.select_for_update().select_related(
            "inventory", "inventory__product"
        )
    )
    all_active_unexpired = reservations and all(
        r.status == StockReservation.Status.ACTIVE and r.expires_at > now for r in reservations
    )

    if all_active_unexpired:
        for res in reservations:
            inv = Inventory.objects.select_for_update().get(id=res.inventory_id)
            inv.stock = max(0, inv.stock - res.quantity)
            inv.reserved_stock = max(0, inv.reserved_stock - res.quantity)
            inv.save(update_fields=["stock", "reserved_stock", "updated_at"])
            res.status = StockReservation.Status.CONSUMED
            res.save(update_fields=["status", "updated_at"])
    else:
        # Late payment path: try to re-reserve stock cleanly; if gone, refund and notify buyer
        locked_invs = {}
        for res in sorted(reservations, key=lambda r: r.inventory_id):
            locked_invs[res.inventory_id] = Inventory.objects.select_for_update().get(
                id=res.inventory_id
            )
        can_fulfill = all(
            locked_invs[r.inventory_id].available_stock >= r.quantity for r in reservations
        )
        if not can_fulfill:
            # Release any still-active reservations owned by this order
            for res in reservations:
                if res.status == StockReservation.Status.ACTIVE:
                    inv = locked_invs[res.inventory_id]
                    inv.reserved_stock = max(0, inv.reserved_stock - res.quantity)
                    inv.save(update_fields=["reserved_stock", "updated_at"])
                    res.status = StockReservation.Status.EXPIRED
                    res.save(update_fields=["status", "updated_at"])
            if payment:
                payment.status = Payment.Status.REFUNDED
                payment.save(update_fields=["status", "updated_at"])
            order.payment_status = Order.PaymentStatus.REFUNDED
            order.save(update_fields=["payment_status", "updated_at"])
            for sub in order.seller_orders.all():
                sub.status = SellerOrder.Status.CANCELLED
                sub.save(update_fields=["status", "updated_at"])
                OrderStatusHistory.objects.create(
                    seller_order=sub,
                    from_status=SellerOrder.Status.PENDING,
                    to_status=SellerOrder.Status.CANCELLED,
                    note="Late payment after reservation expiry; stock exhausted — refunded automatically.",
                )
                if hasattr(sub, "commission"):
                    sub.commission.status = SellerCommission.Status.REVERSED
                    sub.commission.save(update_fields=["status", "updated_at"])
                RefundRequest.objects.create(
                    seller_order=sub,
                    requester=order.buyer,
                    reason="Late payment after reservation expiry when stock was sold out.",
                    requested_amount=sub.net_payable_amount,
                    approved_amount=sub.net_payable_amount,
                    status=RefundRequest.Status.REFUNDED,
                    refunded_at=now,
                )
            Notification.objects.create(
                user=order.buyer,
                kind=Notification.Kind.REFUND_UPDATE,
                title=f"Order {order.order_number} refunded",
                body="Payment arrived after the 15-minute reservation expired and stock sold out. Full refund issued.",
                link_url="/orders/",
            )
            record_audit_log(
                actor=order.buyer,
                action="payment.late_stock_exhausted_refund",
                target_type="Order",
                target_id=order.id,
            )
            return True, "Late payment refunded due to exhausted stock."

        # Stock available on late payment: consume directly
        for res in reservations:
            inv = locked_invs[res.inventory_id]
            if res.status == StockReservation.Status.ACTIVE:
                inv.reserved_stock = max(0, inv.reserved_stock - res.quantity)
            inv.stock = max(0, inv.stock - res.quantity)
            inv.save(update_fields=["stock", "reserved_stock", "updated_at"])
            res.status = StockReservation.Status.CONSUMED
            res.save(update_fields=["status", "updated_at"])

    # Success path: finalize payment, confirm sub-orders, update sales & notifications
    if payment:
        payment.status = Payment.Status.SUCCEEDED
        payment.provider_reference = provider_event_id
        payment.save(update_fields=["status", "provider_reference", "updated_at"])
    order.payment_status = Order.PaymentStatus.PAID
    order.save(update_fields=["payment_status", "updated_at"])

    now_ts = timezone.now()
    for sub in order.seller_orders.select_related("seller", "seller__user").prefetch_related(
        "items", "shipments"
    ):
        sub.status = SellerOrder.Status.CONFIRMED
        sub.confirmed_at = now_ts
        sub.save(update_fields=["status", "confirmed_at", "updated_at"])
        OrderStatusHistory.objects.create(
            seller_order=sub,
            from_status=SellerOrder.Status.PENDING,
            to_status=SellerOrder.Status.CONFIRMED,
            changed_by=order.buyer,
            note="Payment verified server-side.",
        )

        # Expire competing accepted offers on second-hand items and mark buyer's offer used
        for item in sub.items.select_related("product"):
            if item.product:
                item.product.sales_count += item.quantity
                item.product.save(update_fields=["sales_count", "updated_at"])
                inv = Inventory.objects.filter(product=item.product, variant=item.variant).first()
                if inv and inv.available_stock <= item.product.low_stock_threshold:
                    Notification.objects.create(
                        user=sub.seller.user,
                        kind=Notification.Kind.LOW_STOCK,
                        title=f"Low stock alert: {item.product.title}",
                        body=f"Only {inv.available_stock} unit(s) remaining.",
                        link_url="/seller/inventory/",
                    )
                if item.product.is_secondhand:
                    PriceOffer.objects.filter(
                        product=item.product,
                        buyer=order.buyer,
                        status=PriceOffer.Status.ACCEPTED,
                    ).update(status=PriceOffer.Status.USED)
                    competing = PriceOffer.objects.filter(
                        product=item.product,
                        status=PriceOffer.Status.ACCEPTED,
                    ).exclude(buyer=order.buyer)
                    for comp in competing:
                        comp.status = PriceOffer.Status.EXPIRED
                        comp.save(update_fields=["status", "updated_at"])
                        Notification.objects.create(
                            user=comp.buyer,
                            kind=Notification.Kind.OFFER_UPDATE,
                            title=f"Offer expired for {item.product.title}",
                            body="This second-hand item sold to another buyer.",
                            link_url=f"/products/{item.product.slug}/",
                        )

        Notification.objects.create(
            user=sub.seller.user,
            kind=Notification.Kind.ORDER_UPDATE,
            title=f"New order {sub.sub_order_number}",
            body=f"Order confirmed for ৳{sub.net_payable_amount:,.2f}.",
            link_url=f"/seller/orders/{sub.sub_order_number}/",
        )

    Notification.objects.create(
        user=order.buyer,
        kind=Notification.Kind.ORDER_UPDATE,
        title=f"Order {order.order_number} confirmed",
        body="Your payment was verified and sellers have been notified.",
        link_url="/orders/",
    )

    # Clear user's cart after confirmed payment
    user_cart = Cart.objects.filter(user=order.buyer).first()
    if user_cart:
        user_cart.items.all().delete()

    return True, "Payment verified and order confirmed."


@transaction.atomic
def cancel_seller_suborder(sub_order: SellerOrder, actor, reason: str = "Cancelled") -> Decimal:
    """Cancel one SellerOrder safely, refunding exact post-coupon share & reversing commission."""
    if sub_order.status in {
        SellerOrder.Status.SHIPPED,
        SellerOrder.Status.DELIVERED,
        SellerOrder.Status.CANCELLED,
    }:
        raise ValidationError("This sub-order cannot be cancelled at its current stage.")

    prev_status = sub_order.status
    sub_order.status = SellerOrder.Status.CANCELLED
    sub_order.save(update_fields=["status", "updated_at"])

    # Restore stock or release active reservations
    order = sub_order.order
    for item in sub_order.items.select_related("product", "variant"):
        if not item.product:
            continue
        inv = (
            Inventory.objects.select_for_update()
            .filter(product=item.product, variant=item.variant)
            .first()
        )
        if not inv:
            continue
        if order.payment_status == Order.PaymentStatus.PAID:
            inv.stock += item.quantity
            inv.save(update_fields=["stock", "updated_at"])
        else:
            res = (
                StockReservation.objects.select_for_update()
                .filter(
                    order=order,
                    inventory=inv,
                    status=StockReservation.Status.ACTIVE,
                )
                .first()
            )
            if res:
                inv.reserved_stock = max(0, inv.reserved_stock - res.quantity)
                inv.save(update_fields=["reserved_stock", "updated_at"])
                res.status = StockReservation.Status.RELEASED
                res.save(update_fields=["status", "updated_at"])

    # Reverse matching commission
    if hasattr(sub_order, "commission"):
        sub_order.commission.status = SellerCommission.Status.REVERSED
        sub_order.commission.save(update_fields=["status", "updated_at"])

    refund_amount = Decimal("0.00")
    if order.payment_status in {Order.PaymentStatus.PAID, Order.PaymentStatus.PARTIALLY_REFUNDED}:
        refund_amount = sub_order.net_payable_amount
        RefundRequest.objects.create(
            seller_order=sub_order,
            requester=order.buyer,
            reason=reason,
            requested_amount=refund_amount,
            approved_amount=refund_amount,
            status=RefundRequest.Status.REFUNDED,
            reviewed_by=actor,
            refunded_at=timezone.now(),
        )
        all_cancelled = not order.seller_orders.exclude(
            status=SellerOrder.Status.CANCELLED
        ).exists()
        order.payment_status = (
            Order.PaymentStatus.REFUNDED
            if all_cancelled
            else Order.PaymentStatus.PARTIALLY_REFUNDED
        )
        order.save(update_fields=["payment_status", "updated_at"])

    OrderStatusHistory.objects.create(
        seller_order=sub_order,
        from_status=prev_status,
        to_status=SellerOrder.Status.CANCELLED,
        changed_by=actor,
        note=reason,
    )

    Notification.objects.create(
        user=order.buyer,
        kind=Notification.Kind.ORDER_UPDATE,
        title=f"Sub-order {sub_order.sub_order_number} cancelled",
        body=reason if refund_amount == 0 else f"{reason} (Refunded ৳{refund_amount:,.2f}).",
        link_url=f"/orders/{sub_order.sub_order_number}/",
    )
    return refund_amount


@transaction.atomic
def issue_handover_code(sub_order: SellerOrder) -> str:
    """Create or refresh a hashed 6-digit handover code expiring in 72 hours."""
    raw_code = f"{secrets.randbelow(900000) + 100000}"
    HandoverCode.objects.update_or_create(
        seller_order=sub_order,
        defaults={
            "code_hash": make_password(raw_code),
            "attempts": 0,
            "max_attempts": 5,
            "expires_at": timezone.now() + timedelta(hours=72),
            "verified_at": None,
        },
    )
    return raw_code


@transaction.atomic
def verify_handover_code(sub_order: SellerOrder, submitted_code: str, actor) -> tuple[bool, str]:
    """Verify buyer handover code (max 5 attempts, expiry enforced) and mark delivered."""
    hc = HandoverCode.objects.select_for_update().filter(seller_order=sub_order).first()
    if not hc:
        return False, "No handover code has been issued for this order."
    if hc.verified_at:
        return False, "Handover code was already used."
    if hc.expires_at <= timezone.now():
        return False, "Handover code has expired."
    if hc.attempts >= hc.max_attempts:
        return False, "Maximum verification attempts (5) exceeded."

    if not check_password((submitted_code or "").strip(), hc.code_hash):
        hc.attempts += 1
        hc.save(update_fields=["attempts", "updated_at"])
        remaining = max(0, hc.max_attempts - hc.attempts)
        return False, f"Invalid handover code. {remaining} attempt(s) remaining."

    now = timezone.now()
    hc.verified_at = now
    hc.save(update_fields=["verified_at", "updated_at"])

    prev = sub_order.status
    sub_order.status = SellerOrder.Status.DELIVERED
    sub_order.delivered_at = now
    sub_order.save(update_fields=["status", "delivered_at", "updated_at"])
    sub_order.shipments.update(delivered_at=now)
    if hasattr(sub_order, "commission"):
        sub_order.commission.status = SellerCommission.Status.SETTLED
        sub_order.commission.save(update_fields=["status", "updated_at"])

    OrderStatusHistory.objects.create(
        seller_order=sub_order,
        from_status=prev,
        to_status=SellerOrder.Status.DELIVERED,
        changed_by=actor,
        note="Handover code verified in person.",
    )
    Notification.objects.create(
        user=sub_order.order.buyer,
        kind=Notification.Kind.ORDER_UPDATE,
        title=f"Order {sub_order.sub_order_number} delivered",
        body="In-person handover confirmed.",
        link_url=f"/orders/{sub_order.sub_order_number}/",
    )
    return True, "Handover verified. Order marked as delivered."


def recalculate_product_rating(product: Product) -> None:
    """Update product rating_avg and review_count from visible verified reviews."""
    agg = Review.objects.filter(product=product, is_visible=True).aggregate(
        avg=Avg("rating"),
        cnt=Count("id"),
    )
    product.rating_avg = _q2(Decimal(str(agg["avg"] or 0)))
    product.review_count = agg["cnt"] or 0
    product.save(update_fields=["rating_avg", "review_count", "updated_at"])
