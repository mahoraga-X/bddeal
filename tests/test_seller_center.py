"""Tests for Seller Center formulas, isolation, empty states, and inventory pagination/updates."""

from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import Role, SellerProfile, User, UserRole
from apps.analytics.services import build_seller_dashboard_payload, build_seller_inventory_payload
from apps.catalog.models import Category, Inventory, Product
from apps.orders.models import Order, OrderItem, RefundRequest, SellerCommission, SellerOrder


def _make_approved_seller(email: str, store_name: str, slug: str) -> SellerProfile:
    user = User.objects.create_user(email=email, password="StrongPassword!1", full_name=store_name)
    role, _ = Role.objects.get_or_create(code=Role.Code.SELLER, defaults={"name": "Seller"})
    UserRole.objects.create(user=user, role=role)
    return SellerProfile.objects.create(
        user=user,
        store_name=store_name,
        slug=slug,
        verification_status=SellerProfile.VerificationStatus.APPROVED,
    )


@pytest.mark.django_db
def test_seller_dashboard_exact_section5_formula():
    """Verify: 2×50 + 1×28 = gross 128, discount 8, refund 20, commission 10 -> net 90, orders 1, AOV 120."""
    seller = _make_approved_seller("formula@bdeal.test", "Formula Shop", "formula-shop")
    buyer = User.objects.create_user(email="bformula@bdeal.test", password="StrongPassword!1", full_name="Buyer")
    cat = Category.objects.create(name="Home Decor", slug="home-decor")
    p1 = Product.objects.create(
        seller=seller, category=cat, title="Lamp", slug="lamp-f", description="d",
        price=Decimal("50.00"), status=Product.Status.PUBLISHED,
    )
    p2 = Product.objects.create(
        seller=seller, category=cat, title="Vase", slug="vase-f", description="d",
        price=Decimal("28.00"), status=Product.Status.PUBLISHED,
    )
    Inventory.objects.create(product=p1, stock=10)
    Inventory.objects.create(product=p2, stock=4)

    order = Order.objects.create(
        order_number="BD-FORM-1",
        buyer=buyer,
        idempotency_key="form-idem-1",
        payment_status=Order.PaymentStatus.PARTIALLY_REFUNDED,
        subtotal_amount=Decimal("128.00"),
        discount_amount=Decimal("8.00"),
        shipping_amount=Decimal("0.00"),
        total_amount=Decimal("120.00"),
    )
    sub = SellerOrder.objects.create(
        order=order,
        seller=seller,
        sub_order_number="BD-FORM-1-S1",
        status=SellerOrder.Status.DELIVERED,
        subtotal_amount=Decimal("128.00"),
        discount_share=Decimal("8.00"),
        shipping_amount=Decimal("0.00"),
        net_payable_amount=Decimal("120.00"),
    )
    OrderItem.objects.create(
        seller_order=sub, product=p1, product_title_snapshot="Lamp", seller_name_snapshot=seller.store_name,
        unit_price=Decimal("50.00"), quantity=2, discount_allocated=Decimal("5.00"), line_total=Decimal("100.00"),
    )
    OrderItem.objects.create(
        seller_order=sub, product=p2, product_title_snapshot="Vase", seller_name_snapshot=seller.store_name,
        unit_price=Decimal("28.00"), quantity=1, discount_allocated=Decimal("3.00"), line_total=Decimal("28.00"),
    )
    SellerCommission.objects.create(
        seller_order=sub,
        seller=seller,
        commission_rate=Decimal("8.33"),
        gross_amount=Decimal("120.00"),
        commission_amount=Decimal("10.00"),
        seller_payout_amount=Decimal("110.00"),
        status=SellerCommission.Status.SETTLED,
    )
    RefundRequest.objects.create(
        seller_order=sub,
        requester=buyer,
        reason="Partial refund",
        requested_amount=Decimal("20.00"),
        approved_amount=Decimal("20.00"),
        status=RefundRequest.Status.REFUNDED,
        refunded_at=timezone.now(),
    )

    payload = build_seller_dashboard_payload(seller, range_key="30d")
    assert payload["kpis"]["gross_sales"]["value"] == 128.0
    assert payload["kpis"]["net_earnings"]["value"] == 90.0
    assert payload["kpis"]["orders"]["value"] == 1
    assert payload["kpis"]["aov"]["value"] == 120.0
    assert payload["kpis"]["gross_sales"]["change"]["label"] == "New"
    assert len(payload["trend"]) == 30


@pytest.mark.django_db
def test_seller_center_isolation_empty_state_and_stock_update(client):
    seller_a = _make_approved_seller("sa@bdeal.test", "Store A", "store-a")
    seller_b = _make_approved_seller("sb@bdeal.test", "Store B", "store-b")
    cat = Category.objects.create(name="Electronics", slug="electronics")
    prod_a = Product.objects.create(
        seller=seller_a, category=cat, title="Headset A", slug="headset-a", description="d",
        price=Decimal("100.00"), status=Product.Status.PUBLISHED, low_stock_threshold=5,
    )
    Inventory.objects.create(product=prod_a, stock=3)

    # Empty seller sees clean zeroed states with no NaN/errors
    empty_dash = build_seller_dashboard_payload(seller_b, range_key="30d")
    assert empty_dash["kpis"]["orders"]["value"] == 0
    assert empty_dash["kpis"]["net_earnings"]["value"] == 0.0
    assert empty_dash["kpis"]["aov"]["value"] == 0.0

    # Seller B cannot see Seller A products or update Seller A stock
    client.force_login(seller_b.user)
    inv_b = client.get("/seller/inventory/data/").json()
    assert inv_b["kpis"]["products"] == 0
    res_block = client.post(f"/seller/inventory/{prod_a.id}/stock/", {"stock": 99})
    assert res_block.status_code == 403

    # Seller A updates own stock
    client.force_login(seller_a.user)
    res_ok = client.post(f"/seller/inventory/{prod_a.id}/stock/", {"stock": 12})
    assert res_ok.status_code == 200 and res_ok.json()["stock"] == 12

    inv_a = build_seller_inventory_payload(seller_a, stock_filter="", query="headset")
    assert inv_a["kpis"]["total_units"] == 12
    assert inv_a["items"][0]["days_left_label"] == "No recent sales"

    # Unapproved seller blocked
    pending_user = User.objects.create_user(email="pend@bdeal.test", password="StrongPassword!1", full_name="Pend")
    UserRole.objects.create(user=pending_user, role=Role.objects.get(code=Role.Code.SELLER))
    SellerProfile.objects.create(user=pending_user, store_name="Pend", slug="pend")
    client.force_login(pending_user)
    assert client.get("/seller/dashboard/data/").status_code == 403
    assert client.get("/seller/inventory/data/").status_code == 403


@pytest.mark.django_db
def test_seller_sidebar_persists_across_seller_center(client):
    """Seller Center sidebar stays visible across Dashboard, Inventory, Orders, Messages, and Products."""
    seller = _make_approved_seller("nav@bdeal.test", "Nav Shop", "nav-shop")
    buyer = User.objects.create_user(email="bnav@bdeal.test", password="StrongPassword!1", full_name="Buyer Nav")
    order = Order.objects.create(
        order_number="BD-NAV-1",
        buyer=buyer,
        idempotency_key="nav-idem-1",
        payment_status=Order.PaymentStatus.PAID,
        subtotal_amount=Decimal("50.00"),
        total_amount=Decimal("50.00"),
    )
    sub = SellerOrder.objects.create(
        order=order,
        seller=seller,
        sub_order_number="BD-NAV-1-S1",
        subtotal_amount=Decimal("50.00"),
        net_payable_amount=Decimal("50.00"),
    )

    client.force_login(seller.user)
    for url in [
        "/seller/dashboard/",
        "/seller/inventory/",
        "/seller/orders/",
        f"/seller/orders/{sub.sub_order_number}/",
        "/messages/",
        "/seller/products/",
    ]:
        resp = client.get(url)
        assert resp.status_code == 200, f"{url} returned {resp.status_code}"
        html = resp.content.decode("utf-8")
        assert 'aria-label="Seller Center"' in html, f"Sidebar missing on {url}"

    # Buyer-only account should NOT get the Seller Center sidebar on /messages/
    client.force_login(buyer)
    buyer_msg = client.get("/messages/")
    assert buyer_msg.status_code == 200
    assert 'aria-label="Seller Center"' not in buyer_msg.content.decode("utf-8")
