"""UI rendering, theme support, RBAC enforcement, and cross-seller isolation tests."""

from decimal import Decimal

import pytest
from django.core.management import call_command

from apps.accounts.models import Role, SellerProfile, User, UserRole
from apps.catalog.models import Category, Inventory, Product


@pytest.mark.django_db
def test_public_pages_render_with_dark_mode_and_compiled_css(client):
    call_command("seed_dev_data")
    routes = [
        "/",
        "/products/",
        "/student/",
        "/secondhand/",
        "/deals/",
        "/wanted/",
        "/assistant/",
        "/compare/",
        "/cart/",
        "/login/",
        "/register/",
        "/register/seller/",
        "/products/organic-linen-overshirt/",
    ]
    for route in routes:
        res = client.get(route)
        assert res.status_code == 200, f"Failed route {route}"
    home_html = client.get("/").content.decode("utf-8")
    assert "static/css/app.css" in home_html
    assert "dark:bg-dark-surface" in home_html
    assert "lh3.googleusercontent.com" not in home_html


@pytest.mark.django_db
def test_rbac_blocks_pending_seller_and_non_admin_and_other_sellers(client):
    call_command("seed_dev_data")
    pending = User.objects.get(email="pending.seller@bdeal.test")
    client.force_login(pending)
    assert client.get("/seller/products/").status_code == 403
    assert client.get("/seller/dashboard/").status_code == 403
    assert client.get("/admin-panel/").status_code == 403

    # Create second approved seller and ensure cross-seller product edit is blocked
    seller_b_user = User.objects.create_user(
        email="sellerb@bdeal.test",
        password="StrongPassword!2026",
        full_name="Seller B",
    )
    seller_role = Role.objects.get(code=Role.Code.SELLER)
    UserRole.objects.create(user=seller_b_user, role=seller_role)
    SellerProfile.objects.create(
        user=seller_b_user,
        store_name="Seller B Store",
        slug="seller-b-store",
        verification_status=SellerProfile.VerificationStatus.APPROVED,
    )
    product_a = Product.objects.get(slug="organic-linen-overshirt")
    client.force_login(seller_b_user)
    assert client.get(f"/seller/products/{product_a.id}/edit/").status_code == 403
    assert client.post(f"/seller/products/{product_a.id}/status/", {"status": "archived"}).status_code == 403


@pytest.mark.django_db
def test_upload_validation_rejects_non_image_file(client):
    from django.core.files.uploadedfile import SimpleUploadedFile

    call_command("seed_dev_data")
    seller_user = User.objects.get(email="campus.seller@bdeal.test")
    cat = Category.objects.first()
    client.force_login(seller_user)
    bad_file = SimpleUploadedFile("script.exe", b"not-an-image", content_type="application/octet-stream")
    res = client.post(
        "/seller/products/new/",
        {
            "title": "Valid Product Title",
            "category": cat.id,
            "description": "Test description",
            "price": Decimal("500.00"),
            "stock": 5,
            "low_stock_threshold": 2,
            "status": Product.Status.PUBLISHED,
            "is_normal": "on",
            "image": bad_file,
        },
    )
    assert res.status_code == 200
    assert not Product.objects.filter(title="Valid Product Title").exists()
    assert Inventory.objects.count() >= 3
