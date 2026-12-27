"""Seed non-PII development data for BDeal Phase 1 verification."""

from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import (
    Address,
    CustomerProfile,
    Role,
    SellerProfile,
    StudentProfile,
    User,
    UserRole,
)
from apps.catalog.models import Category, Inventory, Product, ProductPriceHistory
from apps.orders.models import Coupon


class Command(BaseCommand):
    help = "Seed idempotent, non-PII development roles, users, categories, products, and coupons."

    @transaction.atomic
    def handle(self, *args, **options):
        roles = {}
        for code, name in Role.Code.choices:
            role, _ = Role.objects.get_or_create(code=code, defaults={"name": name})
            roles[code] = role

        # Synthetic non-PII development accounts (passwords only for local dev/tests)
        admin_user, created = User.objects.get_or_create(
            email="admin@bdeal.test",
            defaults={"full_name": "BDeal Dev Admin", "is_staff": True, "is_superuser": True},
        )
        if created:
            admin_user.set_password("DevAdmin!2026")
            admin_user.save()
        UserRole.objects.get_or_create(user=admin_user, role=roles[Role.Code.ADMIN])

        customer_user, created = User.objects.get_or_create(
            email="customer@bdeal.test",
            defaults={"full_name": "Sample Customer"},
        )
        if created:
            customer_user.set_password("DevCustomer!2026")
            customer_user.save()
        UserRole.objects.get_or_create(user=customer_user, role=roles[Role.Code.CUSTOMER])
        CustomerProfile.objects.get_or_create(
            user=customer_user,
            defaults={"phone": "+8801700000001"},
        )
        Address.objects.get_or_create(
            user=customer_user,
            label="Home",
            defaults={
                "recipient_name": "Sample Customer",
                "phone": "+8801700000001",
                "line1": "House 10, Road 4",
                "city": "Dhaka",
                "postal_code": "1205",
                "is_default": True,
            },
        )

        # Multi-role account: customer + verified student + approved seller
        multi_user, created = User.objects.get_or_create(
            email="campus.seller@bdeal.test",
            defaults={"full_name": "Campus Maker Account"},
        )
        if created:
            multi_user.set_password("DevSeller!2026")
            multi_user.save()
        for role_code in (Role.Code.CUSTOMER, Role.Code.STUDENT, Role.Code.SELLER):
            UserRole.objects.get_or_create(user=multi_user, role=roles[role_code])
        CustomerProfile.objects.get_or_create(user=multi_user, defaults={"phone": "+8801700000002"})
        StudentProfile.objects.get_or_create(
            user=multi_user,
            defaults={
                "university_name": "Sample University",
                "university_email": "campus.seller@university.test",
                "status": StudentProfile.Status.VERIFIED,
                "verified_at": timezone.now(),
                "expires_at": timezone.now() + timedelta(days=365),
            },
        )
        approved_seller, _ = SellerProfile.objects.get_or_create(
            user=multi_user,
            defaults={
                "store_name": "NordWeave Studio",
                "slug": "nordweave-studio",
                "description": "Crafted textiles, study gear, and campus essentials.",
                "verification_status": SellerProfile.VerificationStatus.APPROVED,
                "reviewed_by": admin_user,
                "reviewed_at": timezone.now(),
            },
        )

        # Pending seller account to validate approval restrictions
        pending_user, created = User.objects.get_or_create(
            email="pending.seller@bdeal.test",
            defaults={"full_name": "Pending Vendor"},
        )
        if created:
            pending_user.set_password("DevPending!2026")
            pending_user.save()
        UserRole.objects.get_or_create(user=pending_user, role=roles[Role.Code.SELLER])
        SellerProfile.objects.get_or_create(
            user=pending_user,
            defaults={
                "store_name": "Pending Craft Shop",
                "slug": "pending-craft-shop",
                "verification_status": SellerProfile.VerificationStatus.PENDING,
            },
        )

        # Categories
        category_specs = [
            ("Clothing", "clothing", "checkroom", 1),
            ("Electronics", "electronics", "headphones", 2),
            ("Kitchen Fittings", "kitchen-fittings", "faucet", 3),
            ("Accessories", "accessories", "shopping_bag", 4),
            ("Ornaments", "ornaments", "diamond", 5),
            ("Home Decor", "home-decor", "chair", 6),
            ("Textbooks & Study", "textbooks-study", "menu_book", 7),
        ]
        categories = {}
        for name, slug, icon, sort_order in category_specs:
            cat, _ = Category.objects.get_or_create(
                slug=slug,
                defaults={"name": name, "icon": icon, "sort_order": sort_order},
            )
            categories[slug] = cat

        # Products across Normal, Student, and Second-Hand views
        product_specs = [
            {
                "slug": "organic-linen-overshirt",
                "title": "Organic Linen Overshirt",
                "category": categories["clothing"],
                "description": "Breathable woven overshirt crafted for everyday wear.",
                "price": Decimal("2450.00"),
                "previous_price": Decimal("2950.00"),
                "is_normal": True,
                "is_student": False,
                "is_secondhand": False,
                "stock": 18,
                "attributes": {"material": "100% Organic Linen", "color": "Sand"},
            },
            {
                "slug": "ergonomic-laptop-stand-kit",
                "title": "Ergonomic Aluminum Laptop Stand",
                "category": categories["electronics"],
                "description": "Foldable aluminum stand suited for desks and study tables.",
                "price": Decimal("1850.00"),
                "previous_price": Decimal("2200.00"),
                "is_normal": True,
                "is_student": True,
                "is_secondhand": False,
                "campus_zone": "North Campus",
                "stock": 12,
                "attributes": {"material": "Anodized Aluminum", "weight_grams": 320},
            },
            {
                "slug": "pre-owned-algorithms-textbook",
                "title": "Algorithms & Data Structures Textbook",
                "category": categories["textbooks-study"],
                "description": "Pre-owned hardcover edition with clean, unmarked pages.",
                "price": Decimal("950.00"),
                "previous_price": None,
                "is_normal": True,
                "is_student": True,
                "is_secondhand": True,
                "campus_zone": "Student Union",
                "stock": 1,
                "attributes": {"edition": "4th", "language": "English"},
            },
        ]

        for spec in product_specs:
            product, prod_created = Product.objects.get_or_create(
                slug=spec["slug"],
                defaults={
                    "seller": approved_seller,
                    "category": spec["category"],
                    "title": spec["title"],
                    "description": spec["description"],
                    "price": spec["price"],
                    "status": Product.Status.PUBLISHED,
                    "is_normal": spec["is_normal"],
                    "is_student": spec["is_student"],
                    "is_secondhand": spec["is_secondhand"],
                    "campus_zone": spec.get("campus_zone", ""),
                    "attributes": spec["attributes"],
                },
            )
            if prod_created:
                Inventory.objects.create(product=product, stock=spec["stock"])
                if spec["previous_price"] is not None:
                    ProductPriceHistory.objects.create(
                        product=product,
                        old_price=None,
                        new_price=spec["previous_price"],
                        changed_by=multi_user,
                        reason="Initial listing price",
                    )
                    ProductPriceHistory.objects.create(
                        product=product,
                        old_price=spec["previous_price"],
                        new_price=spec["price"],
                        changed_by=multi_user,
                        reason="Seasonal markdown",
                    )
                else:
                    ProductPriceHistory.objects.create(
                        product=product,
                        old_price=None,
                        new_price=spec["price"],
                        changed_by=multi_user,
                        reason="Initial listing price",
                    )

        Coupon.objects.get_or_create(
            code="WELCOME10",
            defaults={
                "description": "10% off orders of ৳1,000 or more (dev sample)",
                "discount_type": Coupon.DiscountType.PERCENT,
                "discount_value": Decimal("10.00"),
                "min_order_amount": Decimal("1000.00"),
                "max_discount_amount": Decimal("500.00"),
                "starts_at": timezone.now() - timedelta(days=1),
                "expires_at": timezone.now() + timedelta(days=90),
                "is_active": True,
            },
        )

        self.stdout.write(self.style.SUCCESS("Seeded BDeal development data successfully."))
