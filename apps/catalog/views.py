"""Catalog, multi-marketplace browsing, product detail, price history, and seller CRUD views."""

from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from apps.accounts.models import Role, SellerProfile
from apps.accounts.permissions import require_approved_seller
from apps.analytics.services import compute_seller_trust_metrics
from apps.catalog.forms import SellerProductForm
from apps.catalog.models import (
    Category,
    FlashSaleItem,
    Inventory,
    Product,
    ProductImage,
    ProductPriceHistory,
    RecentlyViewed,
    WishlistItem,
)
from apps.catalog.services import (
    build_price_history_chart_data,
    enrich_products,
    get_active_flash_deal,
    get_or_create_default_inventory,
    get_personalized_recommendations,
    published_products_qs,
    record_recently_viewed,
    student_marketplace_qs,
    update_product_price_with_history,
)
from apps.core.security import record_audit_log, safe_upload_filename
from apps.orders.models import OrderItem


def _unique_product_slug(title: str) -> str:
    base = slugify(title)[:180] or "product"
    slug = base
    counter = 1
    while Product.objects.filter(slug=slug).exists():
        counter += 1
        slug = f"{base}-{counter}"
    return slug


def _apply_catalog_filters(request, qs):
    query = (request.GET.get("q") or "").strip()
    cat_slug = (request.GET.get("category") or "").strip()
    seller_slug = (request.GET.get("seller") or "").strip()
    campus_zone = (request.GET.get("zone") or "").strip()
    min_price = (request.GET.get("min_price") or "").strip()
    max_price = (request.GET.get("max_price") or "").strip()
    min_rating = (request.GET.get("min_rating") or "").strip()
    in_stock = request.GET.get("in_stock") == "1"
    sort = (request.GET.get("sort") or "newest").strip()

    if query:
        qs = qs.filter(
            Q(title__icontains=query)
            | Q(description__icontains=query)
            | Q(category__name__icontains=query)
            | Q(seller__store_name__icontains=query)
        )
    if cat_slug:
        qs = qs.filter(Q(category__slug=cat_slug) | Q(category__parent__slug=cat_slug))
    if seller_slug:
        qs = qs.filter(seller__slug=seller_slug)
    if campus_zone:
        qs = qs.filter(campus_zone__iexact=campus_zone)
    if min_price:
        try:
            qs = qs.filter(price__gte=Decimal(min_price))
        except InvalidOperation:
            min_price = ""
    if max_price:
        try:
            qs = qs.filter(price__lte=Decimal(max_price))
        except InvalidOperation:
            max_price = ""
    if min_rating:
        try:
            qs = qs.filter(rating_avg__gte=Decimal(min_rating))
        except InvalidOperation:
            min_rating = ""
    if in_stock:
        qs = qs.filter(inventory_records__stock__gt=0).distinct()

    sort_map = {
        "newest": "-created_at",
        "price_asc": "price",
        "price_desc": "-price",
        "rating": "-rating_avg",
        "popular": "-sales_count",
    }
    qs = qs.order_by(sort_map.get(sort, "-created_at"))
    return qs, {
        "q": query,
        "category": cat_slug,
        "seller": seller_slug,
        "zone": campus_zone,
        "min_price": min_price,
        "max_price": max_price,
        "min_rating": min_rating,
        "in_stock": in_stock,
        "sort": sort,
    }


def home_view(request):
    """Home page / Normal Marketplace overview powered strictly by database records."""
    categories = Category.objects.filter(is_active=True, parent__isnull=True)[:6]
    # Prefer products that have local images first, then by sales/rating, keeping 8 real DB cards
    all_featured = list(
        published_products_qs().filter(is_normal=True).order_by("-sales_count", "-rating_avg", "-created_at")
    )
    enriched_all = enrich_products(all_featured)
    with_images = [p for p in enriched_all if p.primary_image_url]
    without_images = [p for p in enriched_all if not p.primary_image_url]
    featured_products = (with_images + without_images)[:8]

    flash_deal = get_active_flash_deal()
    recommendations = get_personalized_recommendations(request.user, limit=4)
    recently_viewed_products = []
    if request.user.is_authenticated:
        rv_ids = list(
            RecentlyViewed.objects.filter(user=request.user).values_list("product_id", flat=True)[
                :4
            ]
        )
        if rv_ids:
            recently_viewed_products = enrich_products(
                published_products_qs().filter(id__in=rv_ids)
            )

    return render(
        request,
        "catalog/home.html",
        {
            "categories": categories,
            "featured_products": featured_products,
            "flash_deal": flash_deal,
            "recommendations": recommendations,
            "recently_viewed": recently_viewed_products,
            "active_nav": "home",
        },
    )


def product_list_view(request):
    """Normal Marketplace browse with search, filters, sorting, and pagination."""
    marketplace = (request.GET.get("marketplace") or "normal").strip()
    if marketplace == "student":
        base_qs = student_marketplace_qs()
        active_nav = "student"
    elif marketplace == "secondhand":
        base_qs = published_products_qs().filter(is_secondhand=True)
        active_nav = "secondhand"
    else:
        base_qs = published_products_qs().filter(is_normal=True)
        active_nav = "shop"

    filtered_qs, filters = _apply_catalog_filters(request, base_qs)
    paginator = Paginator(filtered_qs, 12)
    page_obj = paginator.get_page(request.GET.get("page"))
    page_obj.object_list = enrich_products(page_obj.object_list)

    params = request.GET.copy()
    params.pop("page", None)

    return render(
        request,
        "catalog/product_list.html",
        {
            "page_obj": page_obj,
            "categories": Category.objects.filter(is_active=True),
            "sellers": SellerProfile.objects.filter(
                verification_status=SellerProfile.VerificationStatus.APPROVED
            ),
            "filters": filters,
            "marketplace": marketplace,
            "query_string": params.urlencode(),
            "active_nav": active_nav,
        },
    )


def student_marketplace_view(request):
    """Student Marketplace showing verified active student listings."""
    filtered_qs, filters = _apply_catalog_filters(request, student_marketplace_qs())
    paginator = Paginator(filtered_qs, 12)
    page_obj = paginator.get_page(request.GET.get("page"))
    page_obj.object_list = enrich_products(page_obj.object_list)

    zones = (
        student_marketplace_qs()
        .exclude(campus_zone="")
        .values_list("campus_zone", flat=True)
        .distinct()
    )
    params = request.GET.copy()
    params.pop("page", None)

    return render(
        request,
        "catalog/student_marketplace.html",
        {
            "page_obj": page_obj,
            "categories": Category.objects.filter(is_active=True),
            "zones": zones,
            "filters": filters,
            "query_string": params.urlencode(),
            "active_nav": "student",
        },
    )


def secondhand_marketplace_view(request):
    """Second-Hand Marketplace listing user pre-owned items."""
    filtered_qs, filters = _apply_catalog_filters(
        request,
        published_products_qs().filter(is_secondhand=True),
    )
    paginator = Paginator(filtered_qs, 12)
    page_obj = paginator.get_page(request.GET.get("page"))
    page_obj.object_list = enrich_products(page_obj.object_list)

    params = request.GET.copy()
    params.pop("page", None)

    return render(
        request,
        "catalog/secondhand_marketplace.html",
        {
            "page_obj": page_obj,
            "categories": Category.objects.filter(is_active=True),
            "filters": filters,
            "query_string": params.urlencode(),
            "active_nav": "secondhand",
        },
    )


def deals_view(request):
    """Active server-validated flash sales and price-drop deals."""
    now = timezone.now()
    flash_items = FlashSaleItem.objects.filter(
        flash_sale__is_active=True,
        flash_sale__starts_at__lte=now,
        flash_sale__ends_at__gte=now,
        product__status=Product.Status.PUBLISHED,
        product__seller__verification_status=SellerProfile.VerificationStatus.APPROVED,
    ).select_related("flash_sale", "product", "product__seller", "product__category")
    flash_products = enrich_products([item.product for item in flash_items])
    return render(
        request,
        "catalog/deals.html",
        {"flash_products": flash_products, "active_nav": "shop"},
    )


def product_detail_view(request, slug: str):
    """Product detail page with price history chart, seller trust card, and verified reviews."""
    product = get_object_or_404(
        Product.objects.select_related(
            "seller",
            "seller__user",
            "category",
            "relisted_from_order_item",
        ).prefetch_related("images", "variants", "inventory_records", "price_history"),
        slug=slug,
    )
    is_owner = (
        request.user.is_authenticated
        and getattr(request.user, "seller_profile", None) == product.seller
    )
    is_admin = request.user.is_authenticated and (
        request.user.is_superuser or request.user.has_role(Role.Code.ADMIN)
    )
    if (
        product.status != Product.Status.PUBLISHED
        or product.seller.verification_status != SellerProfile.VerificationStatus.APPROVED
    ) and not (is_owner or is_admin):
        raise PermissionDenied("This product is not currently available.")

    enrich_products([product])
    if request.user.is_authenticated:
        record_recently_viewed(request.user, product)

    price_chart = build_price_history_chart_data(product)
    trust_card = compute_seller_trust_metrics(product.seller)

    in_wishlist = False
    eligible_order_items = []
    if request.user.is_authenticated:
        in_wishlist = WishlistItem.objects.filter(user=request.user, product=product).exists()
        eligible_order_items = list(
            OrderItem.objects.filter(
                product=product,
                seller_order__order__buyer=request.user,
                seller_order__status="delivered",
                review__isnull=True,
            ).select_related("seller_order")
        )

    reviews_qs = product.reviews.filter(is_visible=True).select_related("author")
    review_sort = request.GET.get("review_sort", "newest")
    if review_sort == "highest":
        reviews_qs = reviews_qs.order_by("-rating", "-created_at")
    elif review_sort == "lowest":
        reviews_qs = reviews_qs.order_by("rating", "-created_at")
    else:
        reviews_qs = reviews_qs.order_by("-created_at")

    return render(
        request,
        "catalog/product_detail.html",
        {
            "product": product,
            "images": list(product.images.all()),
            "variants": list(product.variants.filter(is_active=True)),
            "price_chart": price_chart,
            "price_history_rows": list(product.price_history.all()[:15]),
            "trust_card": trust_card,
            "in_wishlist": in_wishlist,
            "eligible_order_items": eligible_order_items,
            "reviews": reviews_qs,
            "review_sort": review_sort,
            "is_owner": is_owner,
            "active_nav": "shop",
        },
    )


def seller_storefront_view(request, slug: str):
    """Public storefront page for an approved seller."""
    seller = get_object_or_404(
        SellerProfile,
        slug=slug,
        verification_status=SellerProfile.VerificationStatus.APPROVED,
    )
    products = enrich_products(
        published_products_qs().filter(seller=seller).order_by("-created_at")
    )
    trust_card = compute_seller_trust_metrics(seller)
    return render(
        request,
        "catalog/seller_storefront.html",
        {"seller": seller, "products": products, "trust_card": trust_card, "active_nav": "shop"},
    )


@require_approved_seller
def seller_product_list(request):
    """Manage products belonging only to the authenticated approved seller."""
    seller = request.user.seller_profile
    products = (
        Product.objects.filter(seller=seller)
        .exclude(status=Product.Status.ARCHIVED)
        .select_related("category")
        .prefetch_related("inventory_records", "images", "price_history")
        .order_by("-created_at")
    )
    enrich_products(products)
    return render(
        request,
        "catalog/seller_product_list.html",
        {"products": products, "seller": seller, "seller_nav": "inventory", "active_nav": "seller"},
    )


def _user_can_list_student(user) -> bool:
    profile = getattr(user, "student_profile", None)
    return bool(user.has_role(Role.Code.STUDENT) and profile and profile.is_currently_verified)


@require_approved_seller
def seller_product_create(request):
    """Create a product listing for the authenticated approved seller."""
    seller = request.user.seller_profile
    can_student = _user_can_list_student(request.user)
    form = SellerProductForm(
        request.POST or None, request.FILES or None, can_list_student=can_student
    )
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            product = form.save(commit=False)
            product.seller = seller
            product.slug = _unique_product_slug(product.title)
            product.attributes = form.cleaned_data["attributes_json"]
            product.save()

            Inventory.objects.create(product=product, stock=form.cleaned_data["stock"])
            ProductPriceHistory.objects.create(
                product=product,
                old_price=None,
                new_price=product.price,
                changed_by=request.user,
                reason="Initial listing price",
            )
            image = form.cleaned_data.get("image")
            if image:
                image.name = safe_upload_filename(image.name)
                ProductImage.objects.create(product=product, image=image, is_primary=True)

            record_audit_log(
                actor=request.user,
                action="product.created",
                target_type="Product",
                target_id=product.id,
                metadata={"title": product.title, "status": product.status},
                request=request,
            )
        messages.success(request, f"Product '{product.title}' created.")
        return redirect("catalog:seller_product_list")

    return render(
        request,
        "catalog/seller_product_form.html",
        {"form": form, "mode": "create", "seller": seller, "seller_nav": "inventory", "active_nav": "seller"},
    )


@require_approved_seller
def seller_product_edit(request, product_id: int):
    """Edit an existing product owned by the authenticated seller."""
    seller = request.user.seller_profile
    product = get_object_or_404(Product, id=product_id)
    if product.seller_id != seller.id:
        raise PermissionDenied("You can only manage your own products.")
    if product.status == Product.Status.ARCHIVED:
        messages.error(request, "Archived products cannot be edited.")
        return redirect("catalog:seller_product_list")

    inventory = get_or_create_default_inventory(product)
    can_student = _user_can_list_student(request.user)
    old_price = product.price

    form = SellerProductForm(
        request.POST or None,
        request.FILES or None,
        instance=product,
        initial_stock=inventory.stock,
        can_list_student=can_student,
    )
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            updated = form.save(commit=False)
            updated.attributes = form.cleaned_data["attributes_json"]
            new_price = updated.price
            # Restore old_price temporarily so helper logs old -> new and fires price drop alerts
            updated.price = old_price
            updated.save()
            if new_price != old_price:
                update_product_price_with_history(
                    updated,
                    new_price,
                    changed_by=request.user,
                    reason="Seller update",
                )

            new_stock = form.cleaned_data["stock"]
            if new_stock < inventory.reserved_stock:
                messages.warning(
                    request,
                    f"Stock adjusted to reserved minimum ({inventory.reserved_stock}).",
                )
                new_stock = inventory.reserved_stock
            inventory.stock = new_stock
            inventory.save(update_fields=["stock", "updated_at"])

            image = form.cleaned_data.get("image")
            if image:
                image.name = safe_upload_filename(image.name)
                has_primary = product.images.filter(is_primary=True).exists()
                ProductImage.objects.create(
                    product=product,
                    image=image,
                    is_primary=not has_primary,
                )

        messages.success(request, f"Updated '{product.title}'.")
        return redirect("catalog:seller_product_list")

    return render(
        request,
        "catalog/seller_product_form.html",
        {
            "form": form,
            "product": product,
            "mode": "edit",
            "seller": seller,
            "seller_nav": "inventory",
            "active_nav": "seller",
        },
    )


@require_approved_seller
@require_POST
def seller_product_status(request, product_id: int):
    """Publish, unpublish, or archive a seller's own product."""
    seller = request.user.seller_profile
    product = get_object_or_404(Product, id=product_id)
    if product.seller_id != seller.id:
        raise PermissionDenied("You can only modify your own products.")

    target_status = request.POST.get("status")
    allowed = {Product.Status.PUBLISHED, Product.Status.UNPUBLISHED, Product.Status.ARCHIVED}
    if target_status not in allowed:
        messages.error(request, "Invalid product status.")
        return redirect("catalog:seller_product_list")

    product.status = target_status
    if target_status == Product.Status.ARCHIVED:
        product.archived_at = timezone.now()
    product.save(update_fields=["status", "archived_at", "updated_at"])
    record_audit_log(
        actor=request.user,
        action=f"product.{target_status}",
        target_type="Product",
        target_id=product.id,
        request=request,
    )
    messages.success(request, f"Product marked as {product.get_status_display()}.")
    return redirect("catalog:seller_product_list")
