"""Catalog query helpers, unified marketplace filtering, price history, and recommendations."""

from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from apps.accounts.models import SellerProfile, StudentProfile, UserRole
from apps.catalog.models import (
    FlashSaleItem,
    Inventory,
    Product,
    ProductPriceHistory,
    RecentlyViewed,
    WishlistItem,
)
from apps.messaging.models import Notification
from apps.orders.models import OrderItem


def published_products_qs():
    """Base queryset of published products belonging to approved sellers."""
    return (
        Product.objects.filter(
            status=Product.Status.PUBLISHED,
            seller__verification_status=SellerProfile.VerificationStatus.APPROVED,
        )
        .select_related("seller", "seller__user", "category")
        .prefetch_related("images", "inventory_records", "price_history")
    )


def student_marketplace_qs():
    """Published student listings whose seller still holds valid, active student status."""
    now = timezone.now()
    active_student_role = UserRole.objects.filter(
        user_id=OuterRef("seller__user_id"),
        role__code="student",
        is_active=True,
    )
    active_student_profile = StudentProfile.objects.filter(
        user_id=OuterRef("seller__user_id"),
        status=StudentProfile.Status.VERIFIED,
    ).filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))

    return (
        published_products_qs()
        .filter(is_student=True)
        .annotate(
            _has_student_role=Exists(active_student_role),
            _has_valid_student_profile=Exists(active_student_profile),
        )
        .filter(_has_student_role=True, _has_valid_student_profile=True)
    )


def get_active_flash_prices(product_ids: list[int]) -> dict[int, Decimal]:
    """Return active flash-sale prices keyed by product_id."""
    if not product_ids:
        return {}
    now = timezone.now()
    items = FlashSaleItem.objects.filter(
        product_id__in=product_ids,
        flash_sale__is_active=True,
        flash_sale__starts_at__lte=now,
        flash_sale__ends_at__gte=now,
    ).select_related("flash_sale")
    result: dict[int, Decimal] = {}
    for item in items:
        existing = result.get(item.product_id)
        if existing is None or item.sale_price < existing:
            result[item.product_id] = item.sale_price
    return result


def get_product_available_stock(product: Product) -> int:
    """Compute total available stock across default or variant inventory rows."""
    records = list(product.inventory_records.all())
    if not records:
        return 0
    return sum(r.available_stock for r in records)


def enrich_products(products) -> list[Product]:
    """Attach display attributes (effective price, real previous price, badges, stock, image) to products."""
    product_list = list(products)
    if not product_list:
        return product_list
    flash_map = get_active_flash_prices([p.id for p in product_list])
    static_products_dir = Path(settings.BASE_DIR) / "static" / "images" / "products"
    now = timezone.now()

    for product in product_list:
        images = list(product.images.all())
        if images:
            product.primary_image_url = images[0].image.url
        else:
            static_jpg = static_products_dir / f"{product.slug}.jpg"
            static_png = static_products_dir / f"{product.slug}.png"
            if static_jpg.exists():
                product.primary_image_url = f"{settings.STATIC_URL}images/products/{product.slug}.jpg"
            elif static_png.exists():
                product.primary_image_url = f"{settings.STATIC_URL}images/products/{product.slug}.png"
            else:
                product.primary_image_url = ""

        avail = get_product_available_stock(product)
        product.available_stock_count = avail
        if avail <= 0:
            product.stock_state = "out_of_stock"
        elif avail <= max(1, product.low_stock_threshold):
            product.stock_state = "low_stock"
        else:
            product.stock_state = "in_stock"

        flash_price = flash_map.get(product.id)
        if flash_price is not None and flash_price < product.price:
            product.effective_price = flash_price
            product.previous_higher_price = product.price
        else:
            product.effective_price = product.price
            # Derive crossed-out price strictly from real prior ProductPriceHistory
            higher_prev = None
            for entry in product.price_history.all():
                if entry.new_price > product.price:
                    higher_prev = entry.new_price
                    break
            product.previous_higher_price = higher_prev

        product.discount_pct = 0
        if product.previous_higher_price and product.previous_higher_price > product.effective_price:
            ratio = (product.previous_higher_price - product.effective_price) / product.previous_higher_price
            product.discount_pct = round(float(ratio) * 100)

        if product.discount_pct > 0:
            product.badge_kind = "discount"
            product.badge_label = f"−{product.discount_pct}%"
        elif product.sales_count >= 10:
            product.badge_kind = "bestseller"
            product.badge_label = "Bestseller"
        elif product.created_at and (now - product.created_at) <= timedelta(days=14):
            product.badge_kind = "new"
            product.badge_label = "New"
        else:
            product.badge_kind = ""
            product.badge_label = ""
    return product_list


def update_product_price_with_history(
    product: Product,
    new_price: Decimal,
    changed_by,
    reason: str = "Seller price update",
) -> None:
    """Update product price, append ProductPriceHistory, and alert wishlist watchers on drops."""
    old_price = product.price
    if old_price == new_price:
        return
    with transaction.atomic():
        product.price = new_price
        product.save(update_fields=["price", "updated_at"])
        ProductPriceHistory.objects.create(
            product=product,
            old_price=old_price,
            new_price=new_price,
            changed_by=changed_by,
            reason=reason,
        )
        if old_price is not None and new_price < old_price:
            watchers = WishlistItem.objects.filter(product=product).select_related(
                "user",
                "user__customer_profile",
            )
            for watch in watchers:
                prefs = (
                    getattr(
                        getattr(watch.user, "customer_profile", None),
                        "notification_preferences",
                        None,
                    )
                    or {}
                )
                if prefs.get("price_drops", True):
                    Notification.objects.create(
                        user=watch.user,
                        kind=Notification.Kind.PRICE_DROP,
                        title=f"Price drop: {product.title}",
                        body=f"Dropped from ৳{old_price:,.2f} to ৳{new_price:,.2f}.",
                        link_url=f"/products/{product.slug}/",
                    )


def sync_student_listings_on_expiry(user) -> int:
    """Remove expired student user's listings from Student Marketplace while preserving Normal listings."""
    profile = getattr(user, "student_profile", None)
    if profile and profile.is_currently_verified and user.has_role("student"):
        return 0
    seller = getattr(user, "seller_profile", None)
    if not seller:
        return 0
    return Product.objects.filter(seller=seller, is_student=True).update(is_student=False)


def record_recently_viewed(user, product: Product) -> None:
    """Track recently viewed products for authenticated users."""
    if not user or not user.is_authenticated:
        return
    RecentlyViewed.objects.update_or_create(
        user=user,
        product=product,
        defaults={"viewed_at": timezone.now()},
    )


def get_personalized_recommendations(user, limit: int = 4) -> list[Product]:
    """Recommend in-stock published products based on user's browsing and purchase categories."""
    if not user or not user.is_authenticated:
        return []
    viewed_cat_ids = list(
        RecentlyViewed.objects.filter(user=user).values_list("product__category_id", flat=True)[:10]
    )
    purchased_cat_ids = list(
        OrderItem.objects.filter(
            seller_order__order__buyer=user, product__isnull=False
        ).values_list("product__category_id", flat=True)[:10]
    )
    cat_ids = list(dict.fromkeys(viewed_cat_ids + purchased_cat_ids))
    if not cat_ids:
        return []
    viewed_product_ids = list(
        RecentlyViewed.objects.filter(user=user).values_list("product_id", flat=True)[:10]
    )
    qs = (
        published_products_qs()
        .filter(category_id__in=cat_ids)
        .exclude(id__in=viewed_product_ids[:4])
        .exclude(seller__user=user)
        .order_by("-rating_avg", "-sales_count")[:limit]
    )
    return enrich_products(qs)


def build_price_history_chart_data(product: Product) -> dict:
    """Prepare SVG polyline coordinates and point labels from real ProductPriceHistory."""
    entries = list(product.price_history.order_by("created_at", "id"))
    if not entries:
        return {"has_history": False, "points": [], "polyline": "", "min_price": 0, "max_price": 0}

    prices = [float(e.new_price) for e in entries]
    min_p = min(prices)
    max_p = max(prices)
    span = max(max_p - min_p, 1.0)
    width = 360
    height = 120
    pad_x = 18
    pad_y = 16
    usable_w = width - 2 * pad_x
    usable_h = height - 2 * pad_y

    points = []
    coords = []
    count = len(entries)
    for idx, entry in enumerate(entries):
        x = pad_x + (usable_w / 2 if count == 1 else (idx / (count - 1)) * usable_w)
        y = pad_y + usable_h - (((float(entry.new_price) - min_p) / span) * usable_h)
        coords.append(f"{x:.1f},{y:.1f}")
        points.append(
            {
                "x": round(x, 1),
                "y": round(y, 1),
                "price": entry.new_price,
                "date": entry.created_at,
                "reason": entry.reason or "Price update",
            }
        )

    return {
        "has_history": True,
        "points": points,
        "polyline": " ".join(coords),
        "min_price": Decimal(str(min_p)),
        "max_price": Decimal(str(max_p)),
        "width": width,
        "height": height,
    }


def get_active_flash_deal():
    """Return active FlashSale and its primary item if any exist."""
    now = timezone.now()
    item = (
        FlashSaleItem.objects.filter(
            flash_sale__is_active=True,
            flash_sale__starts_at__lte=now,
            flash_sale__ends_at__gte=now,
            product__status=Product.Status.PUBLISHED,
            product__seller__verification_status=SellerProfile.VerificationStatus.APPROVED,
        )
        .select_related("flash_sale", "product", "product__seller", "product__category")
        .order_by("flash_sale__ends_at")
        .first()
    )
    if not item:
        return None
    remaining = item.flash_sale.ends_at - now
    if remaining < timedelta(0):
        return None
    return item


def get_or_create_default_inventory(product: Product) -> Inventory:
    """Return the default Inventory row for a product."""
    inv, _ = Inventory.objects.get_or_create(product=product, variant=None, defaults={"stock": 0})
    return inv
