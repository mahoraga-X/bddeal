"""Analytics services: Seller Trust Card, Seller Dashboard charts, Inventory visuals, and Admin KPIs."""

import math
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import F, Sum
from django.db.models.functions import TruncDay, TruncMonth, TruncWeek

from apps.accounts.models import SellerProfile, User
from apps.catalog.models import Inventory, Product
from apps.messaging.models import Conversation
from apps.orders.models import Order, OrderItem, RefundRequest, SellerCommission, SellerOrder

CHART_PALETTE = [
    "#903F00",  # primary
    "#005998",  # tertiary
    "#15803D",  # success
    "#FEA619",  # secondary container
    "#B45309",  # warning
    "#855300",  # secondary
]


def _donut_segments(items: list[dict]) -> list[dict]:
    """Compute SVG stroke-dasharray / stroke-dashoffset segments for a donut chart (r=40)."""
    total = sum(i["value"] for i in items)
    if total <= 0:
        return []
    circumference = 2 * math.pi * 40  # ~251.327
    offset = 0.0
    result = []
    for idx, item in enumerate(items):
        if item["value"] <= 0:
            continue
        pct_val = item["value"] / total
        dash = pct_val * circumference
        result.append(
            {
                "label": item["label"],
                "value": item["value"],
                "display_value": item.get("display_value", str(item["value"])),
                "pct": round(pct_val * 100, 1),
                "color": CHART_PALETTE[idx % len(CHART_PALETTE)],
                "dash": f"{dash:.2f} {circumference:.2f}",
                "offset": f"{-offset:.2f}",
            }
        )
        offset += dash
    return result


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

    # Response time from real buyer -> seller conversation turns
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
    """Compute real Seller Dashboard KPIs and chart datasets (trends, best-sellers, status, categories)."""
    paid_subs = SellerOrder.objects.filter(
        seller=seller,
        order__payment_status__in=[
            Order.PaymentStatus.PAID,
            Order.PaymentStatus.PARTIALLY_REFUNDED,
        ],
    ).exclude(status=SellerOrder.Status.CANCELLED)

    all_subs = SellerOrder.objects.filter(seller=seller)
    pending_orders = all_subs.filter(
        status__in=[
            SellerOrder.Status.PENDING,
            SellerOrder.Status.CONFIRMED,
            SellerOrder.Status.PROCESSING,
        ]
    ).count()

    comm_agg = (
        SellerCommission.objects.filter(
            seller=seller,
            seller_order__in=paid_subs,
        )
        .exclude(status=SellerCommission.Status.REVERSED)
        .aggregate(
            payout=Sum("seller_payout_amount"),
            gross=Sum("gross_amount"),
        )
    )
    net_revenue = comm_agg["payout"] or Decimal("0.00")
    gross_sales = comm_agg["gross"] or Decimal("0.00")

    products_qs = Product.objects.filter(seller=seller).exclude(status=Product.Status.ARCHIVED)
    product_count = products_qs.count()
    low_stock_count = Inventory.objects.filter(
        product__in=products_qs,
        stock__lte=F("product__low_stock_threshold"),
    ).count()

    # Trend series (line/area chart)
    trunc_fn = {"weekly": TruncWeek, "monthly": TruncMonth}.get(period, TruncDay)
    trend_rows = list(
        paid_subs.annotate(bucket=trunc_fn("created_at"))
        .values("bucket")
        .annotate(revenue=Sum("net_payable_amount"))
        .order_by("bucket")[:14]
    )
    trend_points = []
    trend_polyline = ""
    if trend_rows:
        vals = [float(r["revenue"] or 0) for r in trend_rows]
        max_v = max(max(vals), 1.0)
        w, h, px, py = 460, 150, 20, 18
        uw, uh = w - 2 * px, h - 2 * py
        coords = []
        for idx, r in enumerate(trend_rows):
            x = px + (uw / 2 if len(trend_rows) == 1 else (idx / (len(trend_rows) - 1)) * uw)
            y = py + uh - ((float(r["revenue"] or 0) / max_v) * uh)
            coords.append(f"{x:.1f},{y:.1f}")
            trend_points.append(
                {
                    "x": round(x, 1),
                    "y": round(y, 1),
                    "label": r["bucket"].strftime("%b %d") if r["bucket"] else "",
                    "value": r["revenue"] or Decimal("0.00"),
                }
            )
        trend_polyline = " ".join(coords)

    # Bar chart: best-selling products
    best_rows = list(
        OrderItem.objects.filter(seller_order__in=paid_subs)
        .values("product_title_snapshot")
        .annotate(qty=Sum("quantity"), rev=Sum("line_total"))
        .order_by("-qty")[:5]
    )
    max_best_qty = max([r["qty"] or 0 for r in best_rows] + [1])
    best_sellers = [
        {
            "title": r["product_title_snapshot"],
            "qty": r["qty"] or 0,
            "revenue": r["rev"] or Decimal("0.00"),
            "pct": round(((r["qty"] or 0) / max_best_qty) * 100),
        }
        for r in best_rows
    ]

    # Donut: order status breakdown
    status_counts = defaultdict(int)
    for sub in all_subs:
        status_counts[sub.get_status_display()] += 1
    status_donut = _donut_segments([{"label": k, "value": v} for k, v in status_counts.items()])

    # Donut: sales by category
    cat_totals = defaultdict(float)
    for item in OrderItem.objects.filter(seller_order__in=paid_subs).select_related(
        "product__category"
    ):
        cat_name = item.product.category.name if item.product else "Uncategorized"
        cat_totals[cat_name] += float(item.line_total)
    category_donut = _donut_segments(
        [{"label": k, "value": v, "display_value": f"৳{v:,.0f}"} for k, v in cat_totals.items()]
    )

    return {
        "kpis": {
            "total_sales": gross_sales,
            "revenue": net_revenue,
            "order_count": all_subs.count(),
            "pending_orders": pending_orders,
            "product_count": product_count,
            "low_stock_count": low_stock_count,
        },
        "period": period,
        "trend_points": trend_points,
        "trend_polyline": trend_polyline,
        "best_sellers": best_sellers,
        "status_donut": status_donut,
        "category_donut": category_donut,
        "trust_card": compute_seller_trust_metrics(seller),
    }


def build_seller_inventory_data(seller: SellerProfile) -> dict:
    """Build Inventory Management visual chart data and low/out-of-stock alerts."""
    products = (
        Product.objects.filter(seller=seller)
        .exclude(status=Product.Status.ARCHIVED)
        .select_related("category")
        .prefetch_related("inventory_records")
        .order_by("title")
    )
    in_stock = 0
    low_stock = 0
    out_of_stock = 0
    items = []
    alerts = []

    for p in products:
        avail = sum(inv.available_stock for inv in p.inventory_records.all())
        threshold = max(1, p.low_stock_threshold)
        if avail <= 0:
            state = "out_of_stock"
            out_of_stock += 1
            alerts.append({"product": p, "available": avail, "state": "Out of Stock"})
        elif avail <= threshold:
            state = "low_stock"
            low_stock += 1
            alerts.append({"product": p, "available": avail, "state": "Low Stock"})
        else:
            state = "in_stock"
            in_stock += 1

        bar_max = max(threshold * 4, avail, 10)
        items.append(
            {
                "product": p,
                "available": avail,
                "threshold": threshold,
                "state": state,
                "fill_pct": min(100, round((avail / bar_max) * 100)),
                "threshold_pct": min(100, round((threshold / bar_max) * 100)),
            }
        )

    health_donut = _donut_segments(
        [
            {"label": "In Stock", "value": in_stock},
            {"label": "Low Stock", "value": low_stock},
            {"label": "Out of Stock", "value": out_of_stock},
        ]
    )
    max_qty = max([i["available"] for i in items] + [1])
    stock_bars = [
        {
            "title": i["product"].title,
            "qty": i["available"],
            "pct": round((i["available"] / max_qty) * 100),
            "state": i["state"],
        }
        for i in items[:8]
    ]
    return {
        "items": items,
        "alerts": alerts,
        "health_donut": health_donut,
        "stock_bars": stock_bars,
        "counts": {"in_stock": in_stock, "low_stock": low_stock, "out_of_stock": out_of_stock},
    }


def build_admin_dashboard_data() -> dict:
    """Compute real platform-wide governance metrics for Admin Dashboard."""
    paid_orders = Order.objects.filter(
        payment_status__in=[Order.PaymentStatus.PAID, Order.PaymentStatus.PARTIALLY_REFUNDED]
    )
    gross_sales = paid_orders.aggregate(total=Sum("total_amount"))["total"] or Decimal("0.00")
    platform_commission = SellerCommission.objects.exclude(
        status=SellerCommission.Status.REVERSED
    ).aggregate(total=Sum("commission_amount"))["total"] or Decimal("0.00")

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
