"""Phase 1 schema, constraint, multi-role, and seed data verification tests."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import Role, SellerProfile, StudentProfile, User, UserRole
from apps.catalog.models import Category, Inventory, Product, ProductPriceHistory
from apps.orders.models import Order, PaymentEvent


@pytest.mark.django_db
def test_health_endpoint(client):
    response = client.get("/health/")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["database"]["connected"] is True


@pytest.mark.django_db
def test_user_can_hold_multiple_roles():
    user = User.objects.create_user(
        email="multi@bdeal.test",
        password="StrongPass!123",
        full_name="Multi User",
    )
    customer_role = Role.objects.create(code=Role.Code.CUSTOMER, name="Customer")
    student_role = Role.objects.create(code=Role.Code.STUDENT, name="Student")
    seller_role = Role.objects.create(code=Role.Code.SELLER, name="Seller")

    UserRole.objects.create(user=user, role=customer_role)
    UserRole.objects.create(user=user, role=student_role)
    UserRole.objects.create(user=user, role=seller_role)

    assert user.has_role(Role.Code.CUSTOMER)
    assert user.has_role(Role.Code.STUDENT)
    assert user.has_role(Role.Code.SELLER)
    assert not user.has_role(Role.Code.ADMIN)
    assert set(user.active_role_codes()) == {"customer", "student", "seller"}


@pytest.mark.django_db
def test_single_product_serves_multiple_marketplaces_with_single_inventory():
    seller_user = User.objects.create_user(
        email="seller@bdeal.test",
        password="StrongPass!123",
        full_name="Seller",
    )
    seller = SellerProfile.objects.create(
        user=seller_user,
        store_name="Campus Store",
        slug="campus-store",
        verification_status=SellerProfile.VerificationStatus.APPROVED,
    )
    category = Category.objects.create(name="Study Gear", slug="study-gear")
    product = Product.objects.create(
        seller=seller,
        category=category,
        title="Scientific Calculator",
        slug="scientific-calculator",
        description="Approved calculator",
        price=Decimal("1200.00"),
        status=Product.Status.PUBLISHED,
        is_normal=True,
        is_student=True,
    )
    inventory = Inventory.objects.create(product=product, stock=5, reserved_stock=1)

    assert product.is_normal and product.is_student
    assert Product.objects.filter(id=product.id).count() == 1
    assert inventory.available_stock == 4


@pytest.mark.django_db
def test_inventory_non_negative_constraints_and_duplicate_payment_event_blocked():
    seller_user = User.objects.create_user(
        email="inv@bdeal.test",
        password="StrongPass!123",
        full_name="Inv",
    )
    seller = SellerProfile.objects.create(
        user=seller_user,
        store_name="Inv Store",
        slug="inv-store",
    )
    category = Category.objects.create(name="Electronics", slug="electronics-test")
    product = Product.objects.create(
        seller=seller,
        category=category,
        title="USB-C Hub",
        slug="usb-c-hub",
        description="Multiport hub",
        price=Decimal("1500.00"),
    )
    ProductPriceHistory.objects.create(product=product, new_price=Decimal("1500.00"))

    with pytest.raises(IntegrityError), transaction.atomic():
        Inventory.objects.create(product=product, stock=-1)

    PaymentEvent.objects.create(
        provider="mock",
        provider_event_id="evt_unique_001",
        event_type="payment.succeeded",
        payload={"ok": True},
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        PaymentEvent.objects.create(
            provider="mock",
            provider_event_id="evt_unique_001",
            event_type="payment.succeeded",
            payload={"ok": True},
        )


@pytest.mark.django_db
def test_order_idempotency_key_unique_and_student_expiry():
    buyer = User.objects.create_user(
        email="buyer@bdeal.test",
        password="StrongPass!123",
        full_name="Buyer",
    )
    student_profile = StudentProfile.objects.create(
        user=buyer,
        status=StudentProfile.Status.VERIFIED,
        expires_at=timezone.now() - timedelta(days=1),
    )
    assert not student_profile.is_currently_verified

    Order.objects.create(
        order_number="BD-1001",
        buyer=buyer,
        idempotency_key="idem-key-1",
        subtotal_amount=Decimal("500.00"),
        total_amount=Decimal("500.00"),
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        Order.objects.create(
            order_number="BD-1002",
            buyer=buyer,
            idempotency_key="idem-key-1",
            subtotal_amount=Decimal("500.00"),
            total_amount=Decimal("500.00"),
        )


@pytest.mark.django_db
def test_seed_dev_data_command_is_idempotent():
    call_command("seed_dev_data")
    call_command("seed_dev_data")

    assert Role.objects.count() == 4
    assert User.objects.filter(email="campus.seller@bdeal.test").exists()
    assert Product.objects.filter(slug="organic-linen-overshirt").exists()
    assert ProductPriceHistory.objects.count() >= 3
