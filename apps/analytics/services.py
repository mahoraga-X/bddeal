"""Analytics services: Seller Trust Card, Seller Center Dashboard & Inventory APIs, and Admin KPIs."""

import math
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import DecimalField, F, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.accounts.models import SellerProfile, User
from apps.catalog.models import Product
from apps.messaging.models import Conversation, Message
from apps.orders.models import Order, OrderItem, RefundRequest, SellerCommission, SellerOrder

DHAKA_TZ = ZoneInfo("Asia/Dhaka")
ZERO = Decimal("0.00")

# Fixed palette slot keys (CSS variables --sc-s1 .. --sc-s6 handle light/dark values)
STATUS_COLOR_KEYS = {
    SellerOrder.Status.PENDING: "s6",
    SellerOrder.Status.CONFIRMED: "s4",
    SellerOrder.Status.PROCESSING: "s3",
    SellerOrder.Status.SHIPPED: "s1",
    SellerOrder.Status.DELIVERED: "s2",
    SellerOrder.Status.CANCELLED: "s5",
}

CATEGORY_COLOR_KEYS = {
    "clothing": "s5",
    "electronics": "s4",
    "kitchen-fittings": "s3",
    "accessories": "s2",
    "ornaments": "s6",
    "home-decor": "s1",
    "textbooks-study": "s4",
    "stationery": "s2",
}

RANGE_DAYS = {
    "7d": 7,
    "30d": 30,
    "90d": 90,
    "12m": 365,
}

# Fixed palette hexes kept for legacy callers / non-Seller Center views
CHART_PALETTE = [
    "#6337DC",
    "#0F9D7A",
    "#D9662B",
    "#2F7FD3",
    "#C0397B",
    "#A87908",
]


def _q2(value: Decimal | int | float | None) -> Decimal:
    if value is None:
        return ZERO
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _cat_color_key(slug: str, idx: int = 0) -> str:
    return CATEGORY_COLOR_KEYS.get(slug, f"s{(idx % 6) + 1}")


def _pct_change(current: Decimal | int, previous: Decimal | int) -> dict:
    cur = Decimal(str(current))
    prev = Decimal(str(previous))
    if prev == 0:
        if cur == 0:
            return {"label": "0%", "direction": "flat", "is_new": False, "value": 0.0}
        return {"label": "New", "direction": "up", "is_new": True, "value": None}
    diff = ((cur - prev) / abs(prev)) * Decimal("100")
    rounded = float(diff.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    direction = "up" if rounded > 0 else ("down" if rounded < 0 else "flat")
    sign = "+" if rounded > 0 else ""
    return {
        "label": f"{sign}{rounded:.1f}%",
        "direction": direction,
        "is_new": False,
        "value": rounded,
    }


def _period_bounds(range_key: str):
    """Return (start_dt, end_dt, prev_start_dt, prev_end_dt, days) anchored in Asia/Dhaka."""
    days = RANGE_DAYS.get(range_key, 30)
    now_local = timezone.now().astimezone(DHAKA_TZ)
    end_date = now_local.date()
    start_date = end_date - timedelta(days=days - 1)
    prev_end_date = start_date - timedelta(days=1)
    prev_start_date = prev_end_date - timedelta(days=days - 1)

    start_dt = datetime.combine(start_date, time.min, tzinfo=DHAKA_TZ)
    end_dt = datetime.combine(end_date, time.max, tzinfo=DHAKA_TZ)
    prev_start_dt = datetime.combine(prev_start_date, time.min, tzinfo=DHAKA_TZ)
    prev_end_dt = datetime.combine(prev_end_date, time.max, tzinfo=DHAKA_TZ)
    return start_dt, end_dt, prev_start_dt, prev_end_dt, start_date, end_date, days


def _paid_order_filter():
    """Server-verified paid orders (including partially/fully refunded so refunds reconcile)."""
    return Q(
        order__payment_status__in=[
            Order.PaymentStatus.PAID,
            Order.PaymentStatus.PARTIALLY_REFUNDED,
            Order.PaymentStatus.REFUNDED,
        ]
    )


def _compute_period_financials(seller: SellerProfile, start_dt: datetime, end_dt: datetime) -> dict:
    """Compute exact seller financials for [start_dt, end_dt] with zero double-counting."""
    # Paid non-cancelled sub-orders placed in this period
    paid_subs = SellerOrder.objects.filter(
        seller=seller,
        created_at__gte=start_dt,
        created_at__lte=end_dt,
    ).filter(_paid_order_filter()).exclude(status=SellerOrder.Status.CANCELLED)

    item_agg = OrderItem.objects.filter(seller_order__in=paid_subs).aggregate(
        gross=Coalesce(
            Sum(F("unit_price") * F("quantity"), output_field=DecimalField(max_digits=14, decimal_places=2)),
            Value(ZERO),
        ),
        discounts=Coalesce(Sum("discount_allocated"), Value(ZERO)),
    )
    gross = _q2(item_agg["gross"])
    discounts = _q2(item_agg["discounts"])
    order_count = paid_subs.distinct().count()

    # Completed refunds counted on the date refunded (fallback updated_at for legacy rows)
    refunds_agg = RefundRequest.objects.filter(
        seller_order__seller=seller,
        status=RefundRequest.Status.REFUNDED,
    ).filter(
        Q(refunded_at__gte=start_dt, refunded_at__lte=end_dt)
        | Q(refunded_at__isnull=True, updated_at__gte=start_dt, updated_at__lte=end_dt)
    ).aggregate(
        total=Coalesce(Sum("approved_amount"), Value(ZERO)),
    )
    refunds = _q2(refunds_agg["total"])

    # Commission from stored SellerCommission records, net of reversals (never hardcoded)
    comm_agg = SellerCommission.objects.filter(
        seller=seller,
        seller_order__in=paid_subs,
    ).exclude(status=SellerCommission.Status.REVERSED).aggregate(
        total=Coalesce(Sum("commission_amount"), Value(ZERO)),
    )
    commission = _q2(comm_agg["total"])

    net_earnings = _q2(gross - discounts - refunds - commission)
    aov = _q2((gross - discounts) / order_count) if order_count > 0 else ZERO

    return {
        "gross_sales": gross,
        "discounts": discounts,
        "refunds": refunds,
        "commission": commission,
        "net_earnings": net_earnings,
        "orders": order_count,
        "aov": aov,
    }


def _bucket_key_for_date(d, granularity: str):
    if granularity == "monthly":
        return d.replace(day=1)
    if granularity == "weekly":
        return d - timedelta(days=d.weekday())
    return d


def _bucket_label(d, granularity: str) -> str:
    if granularity == "monthly":
        return d.strftime("%b %Y")
    if granularity == "weekly":
        return f"Wk {d.strftime('%b %d')}"
    return d.strftime("%b %d")


def _all_buckets(start_date, end_date, granularity: str) -> list:
    buckets = []
    seen = set()
    cur = start_date
    while cur <= end_date:
        key = _bucket_key_for_date(cur, granularity)
        if key not in seen:
            seen.add(key)
            buckets.append(key)
        cur += timedelta(days=1)
    return buckets


def _valid_granularity(range_key: str, requested: str | None) -> str:
    allowed = {
        "7d": ["daily"],
        "30d": ["daily", "weekly"],
        "90d": ["daily", "weekly", "monthly"],
        "12m": ["weekly", "monthly"],
    }.get(range_key, ["daily", "weekly"])
    if requested in allowed:
        return requested
    return allowed[0]


def _product_stock_row(product: Product, sold_map: dict[int, int]) -> dict:
    avail = sum(inv.available_stock for inv in product.inventory_records.all())
    threshold = max(1, product.low_stock_threshold)
    if avail <= 0:
        status = "out"
        status_label = "Out of stock"
    elif avail <= threshold:
        status = "low"
        status_label = "Low stock"
    else:
        status = "in"
        status_label = "In stock"

    sold_30d = int(sold_map.get(product.id, 0))
    if sold_30d <= 0:
        days_left = None
        days_left_label = "No recent sales"
    elif avail <= 0:
        days_left = 0
        days_left_label = "0 days"
    else:
        days_left = math.ceil(avail / (sold_30d / 30.0))
        days_left_label = f"{days_left} day{'s' if days_left != 1 else ''}"

    return {
        "id": product.id,
        "slug": product.slug,
        "title": product.title,
        "category": product.category.name,
        "category_slug": product.category.slug,
        "price": float(_q2(product.price)),
        "stock": avail,
        "low_stock_limit": threshold,
        "stock_value": float(_q2(product.price * avail)),
        "sold_30d": sold_30d,
        "days_left": days_left,
        "days_left_label": days_left_label,
        "stock_status": status,
        "stock_status_label": status_label,
        "product_status": product.status,
        "product_status_label": product.get_status_display(),
        "edit_url": f"/seller/products/{product.id}/edit/",
        "status_url": f"/seller/products/{product.id}/status/",
    }


def _sold_last_30_days_map(seller: SellerProfile) -> dict[int, int]:
    start_dt, end_dt, *_ = _period_bounds("30d")
    rows = (
        OrderItem.objects.filter(
            seller_order__seller=seller,
            seller_order__created_at__gte=start_dt,
            seller_order__created_at__lte=end_dt,
            product__isnull=False,
        )
        .filter(
            Q(
                seller_order__order__payment_status__in=[
                    Order.PaymentStatus.PAID,
                    Order.PaymentStatus.PARTIALLY_REFUNDED,
                ]
            )
        )
        .exclude(seller_order__status=SellerOrder.Status.CANCELLED)
        .values("product_id")
        .annotate(qty=Sum("quantity"))
    )
    return {r["product_id"]: int(r["qty"] or 0) for r in rows}


def _stock_health_summary(seller: SellerProfile) -> dict:
    products = (
        Product.objects.filter(seller=seller)
        .exclude(status=Product.Status.ARCHIVED)
        .select_related("category")
        .prefetch_related("inventory_records")
    )
    sold_map = _sold_last_30_days_map(seller)
    rows = [_product_stock_row(p, sold_map) for p in products]

    in_count = sum(1 for r in rows if r["stock_status"] == "in")
    low_count = sum(1 for r in rows if r["stock_status"] == "low")
    out_count = sum(1 for r in rows if r["stock_status"] == "out")
    total_units = sum(r["stock"] for r in rows)
    total_value = _q2(sum((Decimal(str(r["stock_value"])) for r in rows), ZERO))

    cat_values: dict[str, dict] = {}
    for r in rows:
        entry = cat_values.setdefault(
            r["category_slug"],
            {"label": r["category"], "slug": r["category_slug"], "value": Decimal("0.00")},
        )
        entry["value"] += Decimal(str(r["stock_value"]))

    cat_value_list = sorted(cat_values.values(), key=lambda x: x["value"], reverse=True)
    stock_value_by_cat = [
        {
            "label": e["label"],
            "slug": e["slug"],
            "value": float(_q2(e["value"])),
            "color_key": _cat_color_key(e["slug"], idx),
        }
        for idx, e in enumerate(cat_value_list)
    ]

    restock_soon = sorted(
        [r for r in rows if r["stock_status"] in {"out", "low"}],
        key=lambda r: (0 if r["stock_status"] == "out" else 1, r["days_left"] if r["days_left"] is not None else 9999, r["stock"]),
    )[:8]

    return {
        "rows": rows,
        "counts": {
            "products": len(rows),
            "in_stock": in_count,
            "low_stock": low_count,
            "out_of_stock": out_count,
            "need_restock": low_count + out_count,
            "total_units": total_units,
            "stock_value": float(total_value),
        },
        "health_donut": [
            {"label": "✓ In stock", "value": in_count, "color_key": "good"},
            {"label": "! Low stock", "value": low_count, "color_key": "warn"},
            {"label": "✕ Out of stock", "value": out_count, "color_key": "crit"},
        ],
        "stock_value_by_category": stock_value_by_cat,
        "restock_soon": restock_soon,
    }


def build_seller_dashboard_payload(
    seller: SellerProfile,
    range_key: str = "30d",
    granularity: str | None = None,
) -> dict:
    """Build complete JSON payload for the upgraded BDeal Seller Center Dashboard."""
    if range_key not in RANGE_DAYS:
        range_key = "30d"
    gran = _valid_granularity(range_key, granularity)
    start_dt, end_dt, prev_start_dt, prev_end_dt, start_date, end_date, days = _period_bounds(range_key)

    cur_fin = _compute_period_financials(seller, start_dt, end_dt)
    prev_fin = _compute_period_financials(seller, prev_start_dt, prev_end_dt)

    # Zero-filled sales trend series grouped in Asia/Dhaka
    bucket_keys = _all_buckets(start_date, end_date, gran)
    buckets = {
        k: {"gross": ZERO, "discounts": ZERO, "refunds": ZERO, "commission": ZERO, "orders": 0}
        for k in bucket_keys
    }

    paid_subs = list(
        SellerOrder.objects.filter(
            seller=seller,
            created_at__gte=start_dt,
            created_at__lte=end_dt,
        )
        .filter(_paid_order_filter())
        .exclude(status=SellerOrder.Status.CANCELLED)
        .select_related("commission")
        .prefetch_related("items", "items__product__category")
    )

    cat_sales: dict[str, dict] = {}
    top_products: dict[str, dict] = {}

    for sub in paid_subs:
        local_date = sub.created_at.astimezone(DHAKA_TZ).date()
        bkey = _bucket_key_for_date(local_date, gran)
        if bkey in buckets:
            buckets[bkey]["orders"] += 1
            if hasattr(sub, "commission") and sub.commission.status != SellerCommission.Status.REVERSED:
                buckets[bkey]["commission"] += _q2(sub.commission.commission_amount)
        for item in sub.items.all():
            line_gross = _q2(item.unit_price * item.quantity)
            line_disc = _q2(item.discount_allocated)
            if bkey in buckets:
                buckets[bkey]["gross"] += line_gross
                buckets[bkey]["discounts"] += line_disc

            cat_obj = item.product.category if item.product else None
            cslug = cat_obj.slug if cat_obj else "other"
            cname = cat_obj.name if cat_obj else "Other"
            centry = cat_sales.setdefault(cslug, {"label": cname, "slug": cslug, "value": ZERO})
            centry["value"] += line_gross

            pkey = item.product_title_snapshot
            pentry = top_products.setdefault(
                pkey,
                {"title": pkey, "value": ZERO, "qty": 0},
            )
            pentry["value"] += line_gross
            pentry["qty"] += item.quantity

    # Apply refunds on the exact date refunded (Asia/Dhaka)
    refunds_qs = RefundRequest.objects.filter(
        seller_order__seller=seller,
        status=RefundRequest.Status.REFUNDED,
    ).filter(
        Q(refunded_at__gte=start_dt, refunded_at__lte=end_dt)
        | Q(refunded_at__isnull=True, updated_at__gte=start_dt, updated_at__lte=end_dt)
    )
    for ref in refunds_qs:
        ref_dt = ref.refunded_at or ref.updated_at
        bkey = _bucket_key_for_date(ref_dt.astimezone(DHAKA_TZ).date(), gran)
        if bkey in buckets:
            buckets[bkey]["refunds"] += _q2(ref.approved_amount or ZERO)

    trend = []
    for k in bucket_keys:
        b = buckets[k]
        net = _q2(b["gross"] - b["discounts"] - b["refunds"] - b["commission"])
        aov = _q2((b["gross"] - b["discounts"]) / b["orders"]) if b["orders"] > 0 else ZERO
        trend.append(
            {
                "key": k.isoformat(),
                "label": _bucket_label(k, gran),
                "gross": float(_q2(b["gross"])),
                "net": float(net),
                "refunds": float(_q2(b["refunds"])),
                "orders": b["orders"],
                "aov": float(aov),
            }
        )

    # Category donut: top 5 + Other when > 6 categories
    sorted_cats = sorted(cat_sales.values(), key=lambda x: x["value"], reverse=True)
    if len(sorted_cats) > 6:
        top5 = sorted_cats[:5]
        other_sum = sum((c["value"] for c in sorted_cats[5:]), ZERO)
        sorted_cats = [*top5, {"label": "Other", "slug": "other", "value": other_sum}]
    category_donut = [
        {
            "label": c["label"],
            "slug": c["slug"],
            "value": float(_q2(c["value"])),
            "color_key": _cat_color_key(c["slug"], idx),
        }
        for idx, c in enumerate(sorted_cats)
    ]

    # Order status donut (orders placed in date range; all 6 project statuses with fixed colors)
    status_counts = defaultdict(int)
    for st in (
        SellerOrder.objects.filter(
            seller=seller,
            created_at__gte=start_dt,
            created_at__lte=end_dt,
        ).values_list("status", flat=True)
    ):
        status_counts[st] += 1
    status_donut = [
        {
            "status": code,
            "label": label,
            "value": status_counts.get(code, 0),
            "color_key": STATUS_COLOR_KEYS[code],
        }
        for code, label in SellerOrder.Status.choices
        if status_counts.get(code, 0) > 0
    ]

    # Stock state, chips, and restock soon (ALWAYS current state)
    stock_data = _stock_health_summary(seller)
    open_orders = SellerOrder.objects.filter(
        seller=seller,
        status__in=[
            SellerOrder.Status.PENDING,
            SellerOrder.Status.CONFIRMED,
            SellerOrder.Status.PROCESSING,
        ],
    ).count()
    refunds_to_review = RefundRequest.objects.filter(
        seller_order__seller=seller,
        status__in=[RefundRequest.Status.REQUESTED, RefundRequest.Status.UNDER_REVIEW],
    ).count()
    unread_messages = (
        Message.objects.filter(
            conversation__seller=seller,
            is_read=False,
        )
        .exclude(sender=seller.user)
        .count()
    )

    top_5 = [
        {"title": p["title"], "value": float(_q2(p["value"])), "qty": p["qty"]}
        for p in sorted(top_products.values(), key=lambda x: x["value"], reverse=True)[:5]
    ]

    recent_orders_qs = (
        SellerOrder.objects.filter(seller=seller)
        .select_related("order", "order__buyer")
        .prefetch_related("items")
        .order_by("-created_at")[:8]
    )
    recent_orders = []
    for sub in recent_orders_qs:
        items = list(sub.items.all())
        first_title = items[0].product_title_snapshot if items else sub.sub_order_number
        if len(items) > 1:
            first_title = f"{first_title} +{len(items) - 1} more"
        recent_orders.append(
            {
                "sub_order_number": sub.sub_order_number,
                "product": first_title,
                "buyer": sub.order.buyer.full_name,
                "date": sub.created_at.astimezone(DHAKA_TZ).strftime("%b %d"),
                "status": sub.status,
                "status_label": sub.get_status_display(),
                "amount": float(_q2(sub.net_payable_amount)),
                "url": f"/seller/orders/{sub.sub_order_number}/",
            }
        )

    period_label = f"previous {days} days" if range_key != "12m" else "previous 12 months"
    return {
        "range": range_key,
        "granularity": gran,
        "allowed_granularities": {
            "7d": ["daily"],
            "30d": ["daily", "weekly"],
            "90d": ["daily", "weekly", "monthly"],
            "12m": ["weekly", "monthly"],
        }[range_key],
        "period_label": period_label,
        "currency_symbol": settings.BDEAL_CONFIG.get("CURRENCY_SYMBOL", "৳"),
        "kpis": {
            "net_earnings": {
                "value": float(cur_fin["net_earnings"]),
                "change": _pct_change(cur_fin["net_earnings"], prev_fin["net_earnings"]),
                "spark": [pt["net"] for pt in trend],
            },
            "gross_sales": {
                "value": float(cur_fin["gross_sales"]),
                "change": _pct_change(cur_fin["gross_sales"], prev_fin["gross_sales"]),
                "spark": [pt["gross"] for pt in trend],
            },
            "orders": {
                "value": cur_fin["orders"],
                "change": _pct_change(cur_fin["orders"], prev_fin["orders"]),
                "spark": [pt["orders"] for pt in trend],
            },
            "aov": {
                "value": float(cur_fin["aov"]),
                "change": _pct_change(cur_fin["aov"], prev_fin["aov"]),
                "spark": [pt["aov"] for pt in trend],
            },
        },
        "waterfall": [
            {"label": "Gross sales", "amount": float(cur_fin["gross_sales"]), "kind": "total"},
            {"label": "Discounts", "amount": -float(cur_fin["discounts"]), "kind": "delta"},
            {"label": "Refunds", "amount": -float(cur_fin["refunds"]), "kind": "delta"},
            {"label": "Commission", "amount": -float(cur_fin["commission"]), "kind": "delta"},
            {"label": "Net earnings", "amount": float(cur_fin["net_earnings"]), "kind": "result"},
        ],
        "chips": [
            {"label": f"{open_orders} open orders", "count": open_orders, "url": "/seller/orders/", "icon": "local_shipping"},
            {"label": f"{stock_data['counts']['low_stock']} low stock", "count": stock_data["counts"]["low_stock"], "url": "/seller/inventory/?filter=low", "icon": "warning"},
            {"label": f"{stock_data['counts']['out_of_stock']} out of stock", "count": stock_data["counts"]["out_of_stock"], "url": "/seller/inventory/?filter=out", "icon": "block"},
            {"label": f"{refunds_to_review} refund{'s' if refunds_to_review != 1 else ''} to review", "count": refunds_to_review, "url": "/seller/orders/", "icon": "assignment_return"},
            {"label": f"{unread_messages} unread message{'s' if unread_messages != 1 else ''}", "count": unread_messages, "url": "/messages/", "icon": "chat_bubble"},
        ],
        "trend": trend,
        "category_donut": category_donut,
        "status_donut": status_donut,
        "stock_health_donut": stock_data["health_donut"],
        "top_products": top_5,
        "restock_soon": stock_data["restock_soon"],
        "recent_orders": recent_orders,
        "has_sales": cur_fin["orders"] > 0 or cur_fin["gross_sales"] > 0 or cur_fin["refunds"] > 0,
    }


def build_seller_inventory_payload(
    seller: SellerProfile,
    stock_filter: str = "",
    query: str = "",
    page_num: int = 1,
    per_page: int = 10,
) -> dict:
    """Build JSON payload for Inventory page with global filter/search before pagination."""
    stock_data = _stock_health_summary(seller)
    rows = stock_data["rows"]

    q_clean = (query or "").strip().lower()
    if q_clean:
        rows = [
            r for r in rows if q_clean in r["title"].lower() or q_clean in r["category"].lower()
        ]
    f_clean = (stock_filter or "").strip().lower()
    if f_clean == "low":
        rows = [r for r in rows if r["stock_status"] == "low"]
    elif f_clean == "out":
        rows = [r for r in rows if r["stock_status"] == "out"]
    elif f_clean == "slow":
        rows = [r for r in rows if r["sold_30d"] == 0]

    paginator = Paginator(rows, per_page)
    page_obj = paginator.get_page(page_num)
    max_stock = max([r["stock"] for r in stock_data["rows"]] + [10])

    return {
        "currency_symbol": settings.BDEAL_CONFIG.get("CURRENCY_SYMBOL", "৳"),
        "kpis": stock_data["counts"],
        "health_donut": stock_data["health_donut"],
        "stock_value_by_category": stock_data["stock_value_by_category"],
        "max_stock": max_stock,
        "items": list(page_obj.object_list),
        "pagination": {
            "page": page_obj.number,
            "num_pages": paginator.num_pages,
            "total": paginator.count,
            "has_previous": page_obj.has_previous(),
            "has_next": page_obj.has_next(),
        },
        "filter": f_clean,
        "query": query,
    }


def compute_seller_trust_metrics(seller: SellerProfile) -> dict:
    """Compute Seller Trust Card metrics from real database records (< 5 orders -> Not enough data)."""
    tracked_orders = list(
        SellerOrder.objects.filter(seller=seller).exclude(status=SellerOrder.Status.PENDING)
    )
    if len(tracked_orders) < 5:
        return {"enough_data": False, "order_count": len(tracked_orders)}

    on_time_hours = int(settings.BDEAL_CONFIG.get("ON_TIME_SHIPPING_HOURS", 48))
    shipped_orders = [o for o in tracked_orders if o.confirmed_at and o.shipped_at]
    on_time_count = sum(
        1
        for o in shipped_orders
        if (o.shipped_at - o.confirmed_at) <= timedelta(hours=on_time_hours)
    )
    on_time_rate = (
        round((on_time_count / len(shipped_orders)) * 100, 1) if shipped_orders else 100.0
    )

    cancelled_count = sum(1 for o in tracked_orders if o.status == SellerOrder.Status.CANCELLED)
    cancellation_rate = round((cancelled_count / len(tracked_orders)) * 100, 1)

    convs = Conversation.objects.filter(seller=seller).prefetch_related("messages")
    deltas_hours = []
    for conv in convs:
        last_buyer_ts = None
        for msg in conv.messages.all():
            if msg.sender_id == conv.buyer_id and last_buyer_ts is None:
                last_buyer_ts = msg.created_at
            elif msg.sender_id == seller.user_id and last_buyer_ts is not None:
                deltas_hours.append((msg.created_at - last_buyer_ts).total_seconds() / 3600.0)
                last_buyer_ts = None
    avg_resp = round(sum(deltas_hours) / len(deltas_hours), 1) if deltas_hours else 0.0

    return {
        "enough_data": True,
        "order_count": len(tracked_orders),
        "on_time_rate": on_time_rate,
        "cancellation_rate": cancellation_rate,
        "avg_response_hours": avg_resp,
    }


def build_seller_dashboard_data(seller: SellerProfile, period: str = "daily") -> dict:
    """Backward-compatible wrapper returning Seller Dashboard summary data."""
    range_map = {"daily": "30d", "weekly": "30d", "monthly": "12m"}
    payload = build_seller_dashboard_payload(seller, range_key=range_map.get(period, "30d"), granularity=period)
    return {
        "kpis": {
            "total_sales": Decimal(str(payload["kpis"]["gross_sales"]["value"])),
            "revenue": Decimal(str(payload["kpis"]["net_earnings"]["value"])),
            "order_count": payload["kpis"]["orders"]["value"],
            "pending_orders": payload["chips"][0]["count"],
            "product_count": SellerProfile.objects.filter(id=seller.id).count(),
            "low_stock_count": payload["chips"][1]["count"],
        },
        "status_donut": payload["status_donut"],
        "category_donut": payload["category_donut"],
        "trust_card": compute_seller_trust_metrics(seller),
    }


def build_seller_inventory_data(seller: SellerProfile) -> dict:
    """Backward-compatible wrapper returning Seller Inventory summary data."""
    payload = build_seller_inventory_payload(seller, per_page=100)
    return {
        "items": payload["items"],
        "health_donut": payload["health_donut"],
        "stock_bars": payload["stock_value_by_category"],
        "counts": payload["kpis"],
    }


def build_admin_dashboard_data() -> dict:
    """Compute real platform-wide governance metrics for Admin Dashboard."""
    paid_orders = Order.objects.filter(
        payment_status__in=[Order.PaymentStatus.PAID, Order.PaymentStatus.PARTIALLY_REFUNDED]
    )
    gross_sales = paid_orders.aggregate(total=Sum("total_amount"))["total"] or Decimal("0.00")
    platform_commission = (
        SellerCommission.objects.exclude(status=SellerCommission.Status.REVERSED).aggregate(
            total=Sum("commission_amount")
        )["total"]
        or Decimal("0.00")
    )

    return {
        "kpis": {
            "total_users": User.objects.count(),
            "active_sellers": SellerProfile.objects.filter(
                verification_status=SellerProfile.VerificationStatus.APPROVED
            ).count(),
            "pending_sellers": SellerProfile.objects.filter(
                verification_status=SellerProfile.VerificationStatus.PENDING
            ).count(),
            "total_orders": Order.objects.count(),
            "gross_sales": gross_sales,
            "platform_commission": platform_commission,
            "open_refunds": RefundRequest.objects.filter(
                status__in=[RefundRequest.Status.REQUESTED, RefundRequest.Status.UNDER_REVIEW]
            ).count(),
        },
        "sellers": SellerProfile.objects.select_related("user").order_by(
            "verification_status", "-created_at"
        ),
        "pending_students": User.objects.filter(student_profile__status="pending").select_related(
            "student_profile"
        ),
        "refund_requests": RefundRequest.objects.select_related(
            "seller_order", "requester"
        ).order_by("-created_at")[:25],
        "flagged_users": User.objects.filter(flagged_for_review=True),
        "reported_conversations": Conversation.objects.filter(is_reported=True).select_related(
            "buyer", "seller"
        ),
        "flagged_suspended_orders": SellerOrder.objects.filter(
            flagged_suspended_seller=True
        ).exclude(status__in=[SellerOrder.Status.DELIVERED, SellerOrder.Status.CANCELLED]),
        "products_for_moderation": Product.objects.select_related("seller", "category")
        .exclude(status=Product.Status.ARCHIVED)
        .order_by("-created_at")[:25],
    }
