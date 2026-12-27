"""Idempotent management command to seed demo buyer, seller, student-seller accounts and products."""

from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import (
    CustomerProfile,
    Role,
    SellerProfile,
    StudentProfile,
    User,
    UserRole,
)
from apps.catalog.models import Category, Inventory, Product, ProductPriceHistory

BUYERS = [
    ("Nirjon Al Mahmud", "nirjon@gmail.com"),
    ("Sayada Farhana", "sayada@gmail.com"),
    ("Mushfiqur Rahman Rifat", "mushfiqur@gmail.com"),
    ("Rimon Hasan", "rimon@gmail.com"),
    ("Sabi hahaha", "sabi@gmail.com"),
    ("Rafeed Mostafa Rafi", "rafeed@gmail.com"),
    ("Samiul Mollik", "samiul@gmail.com"),
    ("Ridi Hasan Ratul", "ridi@gmail.com"),
    ("Tasmia Lazim", "tasmia@gmail.com"),
    ("Digonto DS", "digonto@gmail.com"),
]

REGULAR_SELLERS = [
    (
        "Abdullah Al Zobair",
        "abdullah@gmail.com",
        "Zobair Tech Mart",
        "zobair-tech-mart",
        "Gadgets, audio gear, and everyday electronics.",
    ),
    (
        "Minhajul Basir",
        "minhajul@gmail.com",
        "Basir Style House",
        "basir-style-house",
        "Casual apparel, menswear, and seasonal clothing.",
    ),
    (
        "Mithun Halder",
        "mithun@gmail.com",
        "Halder Home & Kitchen",
        "halder-home-kitchen",
        "Practical kitchen fittings and modern home decor.",
    ),
    (
        "Nabila Sultana",
        "nabila@gmail.com",
        "Nabila Crafts & Ornaments",
        "nabila-crafts-ornaments",
        "Handcrafted ornaments, jewelry, and personal accessories.",
    ),
    (
        "Riasat Azim",
        "riasat@gmail.com",
        "Azim Leather & Gear",
        "azim-leather-gear",
        "Durable bags, wallets, and everyday carry accessories.",
    ),
]

STUDENT_SELLERS = [
    (
        "nirjon@gmail.com",
        "Nirjon Campus Corner",
        "nirjon-campus-corner",
        "Engineering textbooks, calculators, and campus study essentials.",
        "North Campus",
    ),
    (
        "tasmia@gmail.com",
        "Tasmia Study Desk",
        "tasmia-study-desk",
        "Stationery, backpacks, organizers, and academic guides.",
        "Student Union",
    ),
]

CATEGORIES = [
    ("Clothing", "clothing", "checkroom", 1),
    ("Electronics", "electronics", "headphones", 2),
    ("Kitchen Fittings", "kitchen-fittings", "faucet", 3),
    ("Accessories", "accessories", "shopping_bag", 4),
    ("Ornaments", "ornaments", "diamond", 5),
    ("Home Decor", "home-decor", "chair", 6),
    ("Textbooks & Study", "textbooks-study", "menu_book", 7),
    ("Stationery", "stationery", "edit", 8),
]

PRODUCTS = [
    # Abdullah Al Zobair (electronics)
    {
        "seller_slug": "zobair-tech-mart",
        "slug": "zobair-anc-wireless-earbuds",
        "title": "PulsePro ANC Wireless Earbuds",
        "category_slug": "electronics",
        "description": "Active noise-cancelling earbuds with 28-hour battery life and USB-C fast charging.",
        "price": Decimal("3250.00"),
        "previous_price": Decimal("3800.00"),
        "stock": 25,
        "is_normal": True,
        "is_student": False,
        "attributes": {"brand": "PulsePro", "battery": "28h", "color": "Matte Black"},
    },
    {
        "seller_slug": "zobair-tech-mart",
        "slug": "zobair-usb-c-7in1-hub",
        "title": "7-in-1 Aluminum USB-C Hub",
        "category_slug": "electronics",
        "description": "Compact hub with 4K HDMI, 3x USB 3.0, SD/microSD reader, and 100W PD passthrough.",
        "price": Decimal("2100.00"),
        "previous_price": None,
        "stock": 30,
        "is_normal": True,
        "is_student": False,
        "attributes": {"ports": "7", "hdmi": "4K 60Hz", "material": "Aluminum"},
    },
    {
        "seller_slug": "zobair-tech-mart",
        "slug": "zobair-mechanical-numpad-keyboard",
        "title": "Compact Wireless Mechanical Keyboard",
        "category_slug": "electronics",
        "description": "75% tactile mechanical keyboard with dual Bluetooth and 2.4GHz connectivity.",
        "price": Decimal("4450.00"),
        "previous_price": Decimal("4950.00"),
        "stock": 14,
        "is_normal": True,
        "is_student": False,
        "attributes": {"layout": "75%", "switches": "Tactile Brown", "wireless": "Yes"},
    },
    # Minhajul Basir (clothing)
    {
        "seller_slug": "basir-style-house",
        "slug": "basir-cotton-polo-olive",
        "title": "Classic Pique Cotton Polo (Olive)",
        "category_slug": "clothing",
        "description": "Breathable 100% combed cotton polo shirt tailored for everyday comfort.",
        "price": Decimal("1150.00"),
        "previous_price": Decimal("1350.00"),
        "stock": 40,
        "is_normal": True,
        "is_student": False,
        "attributes": {"fabric": "100% Cotton", "color": "Olive", "fit": "Regular"},
    },
    {
        "seller_slug": "basir-style-house",
        "slug": "basir-slim-chino-trousers",
        "title": "Stretch Twill Chino Trousers (Khaki)",
        "category_slug": "clothing",
        "description": "Versatile mid-rise chinos made with soft stretch cotton twill.",
        "price": Decimal("1850.00"),
        "previous_price": None,
        "stock": 22,
        "is_normal": True,
        "is_student": False,
        "attributes": {"fabric": "Cotton Twill", "color": "Khaki", "fit": "Slim"},
    },
    {
        "seller_slug": "basir-style-house",
        "slug": "basir-denim-overshirt-indigo",
        "title": "Lightweight Indigo Denim Overshirt",
        "category_slug": "clothing",
        "description": "Layer-ready washed denim overshirt with twin chest pockets.",
        "price": Decimal("2300.00"),
        "previous_price": Decimal("2650.00"),
        "stock": 16,
        "is_normal": True,
        "is_student": False,
        "attributes": {"fabric": "Washed Denim", "color": "Indigo"},
    },
    # Mithun Halder (kitchen & home decor)
    {
        "seller_slug": "halder-home-kitchen",
        "slug": "halder-matte-black-kitchen-faucet",
        "title": "Pull-Down Matte Black Kitchen Faucet",
        "category_slug": "kitchen-fittings",
        "description": "304 stainless steel sink mixer with dual spray modes and ceramic valve.",
        "price": Decimal("3900.00"),
        "previous_price": Decimal("4400.00"),
        "stock": 12,
        "is_normal": True,
        "is_student": False,
        "attributes": {"material": "304 Stainless Steel", "finish": "Matte Black"},
    },
    {
        "seller_slug": "halder-home-kitchen",
        "slug": "halder-spice-rack-organizer",
        "title": "2-Tier Countertop Spice Rack Organizer",
        "category_slug": "kitchen-fittings",
        "description": "Rust-resistant steel rack designed to keep jars and condiments tidy.",
        "price": Decimal("1250.00"),
        "previous_price": None,
        "stock": 28,
        "is_normal": True,
        "is_student": False,
        "attributes": {"tiers": "2", "color": "Charcoal"},
    },
    {
        "seller_slug": "halder-home-kitchen",
        "slug": "halder-ceramic-table-lamp",
        "title": "Minimalist Ceramic Bedside Lamp",
        "category_slug": "home-decor",
        "description": "Warm fabric lampshade paired with a textured stoneware base.",
        "price": Decimal("2150.00"),
        "previous_price": Decimal("2500.00"),
        "stock": 15,
        "is_normal": True,
        "is_student": False,
        "attributes": {"bulb": "E27 Warm LED", "height_cm": "34"},
    },
    # Nabila Sultana (ornaments & accessories)
    {
        "seller_slug": "nabila-crafts-ornaments",
        "slug": "nabila-pearl-drop-earrings",
        "title": "Handcrafted Freshwater Pearl Earrings",
        "category_slug": "ornaments",
        "description": "Delicate gold-plated drop earrings crafted with genuine freshwater pearls.",
        "price": Decimal("850.00"),
        "previous_price": Decimal("1050.00"),
        "stock": 35,
        "is_normal": True,
        "is_student": False,
        "attributes": {"finish": "18K Gold Plated", "stone": "Freshwater Pearl"},
    },
    {
        "seller_slug": "nabila-crafts-ornaments",
        "slug": "nabila-brass-bangle-set",
        "title": "Artisan Engraved Brass Bangle Set",
        "category_slug": "ornaments",
        "description": "Set of 4 lightweight hand-engraved bangles suited for festive or daily wear.",
        "price": Decimal("1200.00"),
        "previous_price": None,
        "stock": 20,
        "is_normal": True,
        "is_student": False,
        "attributes": {"pieces": "4", "material": "Brass"},
    },
    {
        "seller_slug": "nabila-crafts-ornaments",
        "slug": "nabila-silk-scarf-terracotta",
        "title": "Printed Mulberry Silk Scarf (Terracotta)",
        "category_slug": "accessories",
        "description": "Soft square scarf featuring warm geometric motifs.",
        "price": Decimal("980.00"),
        "previous_price": None,
        "stock": 18,
        "is_normal": True,
        "is_student": False,
        "attributes": {"fabric": "Mulberry Silk", "color": "Terracotta"},
    },
    # Riasat Azim (accessories & bags)
    {
        "seller_slug": "azim-leather-gear",
        "slug": "azim-genuine-leather-wallet",
        "title": "Full-Grain Leather Bifold Wallet",
        "category_slug": "accessories",
        "description": "RFID-protected slim bifold wallet with 8 card slots and coin pocket.",
        "price": Decimal("1450.00"),
        "previous_price": Decimal("1700.00"),
        "stock": 32,
        "is_normal": True,
        "is_student": False,
        "attributes": {"material": "Full-Grain Leather", "color": "Espresso Brown"},
    },
    {
        "seller_slug": "azim-leather-gear",
        "slug": "azim-canvas-weekender-bag",
        "title": "Waxed Canvas Travel Duffel Bag",
        "category_slug": "accessories",
        "description": "Water-resistant 35L weekender duffel with reinforced leather straps.",
        "price": Decimal("3600.00"),
        "previous_price": None,
        "stock": 10,
        "is_normal": True,
        "is_student": False,
        "attributes": {"capacity": "35L", "material": "Waxed Canvas"},
    },
    {
        "seller_slug": "azim-leather-gear",
        "slug": "azim-minimalist-leather-belt",
        "title": "Classic Stitched Leather Belt",
        "category_slug": "accessories",
        "description": "Reversible black/brown dress belt with brushed steel buckle.",
        "price": Decimal("950.00"),
        "previous_price": None,
        "stock": 26,
        "is_normal": True,
        "is_student": False,
        "attributes": {"reversible": "Yes", "material": "Leather"},
    },
    # Nirjon Al Mahmud — Student Seller (appears in BOTH Normal & Student Marketplaces)
    {
        "seller_slug": "nirjon-campus-corner",
        "slug": "nirjon-casio-fx991ex-calculator",
        "title": "Casio fx-991EX Scientific Calculator",
        "category_slug": "textbooks-study",
        "description": "ClassWiz 552-function solar scientific calculator approved for university exams.",
        "price": Decimal("1750.00"),
        "previous_price": Decimal("2050.00"),
        "stock": 15,
        "is_normal": True,
        "is_student": True,
        "campus_zone": "North Campus",
        "attributes": {"functions": "552", "power": "Solar + Battery"},
    },
    {
        "seller_slug": "nirjon-campus-corner",
        "slug": "nirjon-discrete-math-textbook",
        "title": "Discrete Mathematics & Its Applications (8th Ed)",
        "category_slug": "textbooks-study",
        "description": "Clean hardcover textbook ideal for CSE, Math, and Engineering undergraduates.",
        "price": Decimal("820.00"),
        "previous_price": None,
        "stock": 8,
        "is_normal": True,
        "is_student": True,
        "campus_zone": "North Campus",
        "attributes": {"edition": "8th", "subject": "Mathematics / CS"},
    },
    {
        "seller_slug": "nirjon-campus-corner",
        "slug": "nirjon-waterproof-laptop-backpack",
        "title": "15.6\" Campus Laptop Backpack (USB Port)",
        "category_slug": "accessories",
        "description": "Padded laptop backpack with water-resistant fabric and external charging port.",
        "price": Decimal("1650.00"),
        "previous_price": Decimal("1950.00"),
        "stock": 20,
        "is_normal": True,
        "is_student": True,
        "campus_zone": "North Campus",
        "attributes": {"fits_laptop": "15.6 inch", "water_resistant": "Yes"},
    },
    {
        "seller_slug": "nirjon-campus-corner",
        "slug": "nirjon-engineering-drawing-kit",
        "title": "Complete Engineering Drawing Instrument Set",
        "category_slug": "stationery",
        "description": "Compass, divider, set squares, protractor, and T-scale inside a carry case.",
        "price": Decimal("680.00"),
        "previous_price": None,
        "stock": 18,
        "is_normal": True,
        "is_student": True,
        "campus_zone": "North Campus",
        "attributes": {"pieces": "10", "case": "Hard Plastic"},
    },
    # Tasmia Lazim — Student Seller (appears in BOTH Normal & Student Marketplaces)
    {
        "seller_slug": "tasmia-study-desk",
        "slug": "tasmia-dot-grid-study-notebook-pack",
        "title": "A5 Dot-Grid Spiral Notebook Pack (Set of 3)",
        "category_slug": "stationery",
        "description": "100gsm bleed-resistant paper notebooks ideal for lecture notes and exam prep.",
        "price": Decimal("540.00"),
        "previous_price": Decimal("650.00"),
        "stock": 35,
        "is_normal": True,
        "is_student": True,
        "campus_zone": "Student Union",
        "attributes": {"size": "A5", "gsm": "100", "quantity": "3 notebooks"},
    },
    {
        "seller_slug": "tasmia-study-desk",
        "slug": "tasmia-pastel-highlighter-pen-bundle",
        "title": "Pastel Highlighters & Gel Pens Study Bundle",
        "category_slug": "stationery",
        "description": "6 no-bleed pastel highlighters paired with 6 quick-dry 0.5mm black gel pens.",
        "price": Decimal("480.00"),
        "previous_price": None,
        "stock": 40,
        "is_normal": True,
        "is_student": True,
        "campus_zone": "Student Union",
        "attributes": {"highlighters": "6", "gel_pens": "6", "tip": "0.5mm"},
    },
    {
        "seller_slug": "tasmia-study-desk",
        "slug": "tasmia-canvas-tote-study-backpack",
        "title": "Minimalist Everyday Campus Backpack",
        "category_slug": "accessories",
        "description": "Lightweight backpack with dedicated notebook, tablet, and water bottle pockets.",
        "price": Decimal("1450.00"),
        "previous_price": Decimal("1750.00"),
        "stock": 14,
        "is_normal": True,
        "is_student": True,
        "campus_zone": "Student Union",
        "attributes": {"color": "Cream Beige", "capacity": "20L"},
    },
    {
        "seller_slug": "tasmia-study-desk",
        "slug": "tasmia-academic-desk-organizer",
        "title": "Wooden Study Desk Organizer & Bookend",
        "category_slug": "textbooks-study",
        "description": "Compact bamboo desk caddy with pen slots, phone stand, and book divider.",
        "price": Decimal("790.00"),
        "previous_price": None,
        "stock": 22,
        "is_normal": True,
        "is_student": True,
        "campus_zone": "Student Union",
        "attributes": {"material": "Bamboo", "compartments": "5"},
    },
]


class Command(BaseCommand):
    help = "Idempotently seed demo buyer, seller, and student-seller accounts plus realistic products."

    @transaction.atomic
    def handle(self, *args, **options):
        roles = {}
        for code, name in Role.Code.choices:
            role, _ = Role.objects.get_or_create(code=code, defaults={"name": name})
            roles[code] = role

        admin_user = User.objects.filter(is_superuser=True).order_by("id").first()

        summary = {
            "buyers_created": 0,
            "buyers_existing": 0,
            "sellers_created": 0,
            "sellers_existing": 0,
            "student_sellers_updated": 0,
            "products_created": 0,
            "products_existing": 0,
        }

        # 1. Seed 10 Buyer Accounts (password: 999..)
        for full_name, email in BUYERS:
            email_clean = email.strip().lower()
            user, created = User.objects.get_or_create(
                email=email_clean,
                defaults={"full_name": full_name, "is_active": True},
            )
            if created:
                user.set_password("999..")
                user.save(update_fields=["password", "updated_at"])
                summary["buyers_created"] += 1
            else:
                summary["buyers_existing"] += 1
            UserRole.objects.get_or_create(user=user, role=roles[Role.Code.CUSTOMER])
            CustomerProfile.objects.get_or_create(user=user)

        # 2. Seed 5 Regular Seller Accounts (password: 888..)
        seller_map = {}
        now = timezone.now()
        for full_name, email, store_name, store_slug, description in REGULAR_SELLERS:
            email_clean = email.strip().lower()
            user, created = User.objects.get_or_create(
                email=email_clean,
                defaults={"full_name": full_name, "is_active": True},
            )
            if created:
                user.set_password("888..")
                user.save(update_fields=["password", "updated_at"])
                summary["sellers_created"] += 1
            else:
                summary["sellers_existing"] += 1
            UserRole.objects.get_or_create(user=user, role=roles[Role.Code.SELLER])
            seller, _ = SellerProfile.objects.get_or_create(
                user=user,
                defaults={
                    "store_name": store_name,
                    "slug": store_slug,
                    "description": description,
                    "verification_status": SellerProfile.VerificationStatus.APPROVED,
                    "reviewed_by": admin_user,
                    "reviewed_at": now,
                },
            )
            seller_map[seller.slug] = seller

        # 3. Grant Student Seller access to Nirjon and Tasmia (password: 777., retain buyer role)
        for email, store_name, store_slug, description, _zone in STUDENT_SELLERS:
            email_clean = email.strip().lower()
            user = User.objects.get(email=email_clean)
            user.set_password("777.")
            user.save(update_fields=["password", "updated_at"])
            for role_code in (Role.Code.CUSTOMER, Role.Code.STUDENT, Role.Code.SELLER):
                UserRole.objects.update_or_create(
                    user=user,
                    role=roles[role_code],
                    defaults={"is_active": True},
                )
            CustomerProfile.objects.get_or_create(user=user)
            StudentProfile.objects.update_or_create(
                user=user,
                defaults={
                    "university_name": "BDeal Partner University",
                    "university_email": f"{email_clean.split('@')[0]}.edu@university.test",
                    "status": StudentProfile.Status.VERIFIED,
                    "verified_at": now,
                    "expires_at": now + timedelta(days=365),
                    "verified_by": admin_user,
                },
            )
            seller, _ = SellerProfile.objects.get_or_create(
                user=user,
                defaults={
                    "store_name": store_name,
                    "slug": store_slug,
                    "description": description,
                    "verification_status": SellerProfile.VerificationStatus.APPROVED,
                    "reviewed_by": admin_user,
                    "reviewed_at": now,
                },
            )
            seller_map[seller.slug] = seller
            summary["student_sellers_updated"] += 1

        # 4. Ensure categories exist
        cat_map = {}
        for name, slug, icon, sort_order in CATEGORIES:
            cat, _ = Category.objects.get_or_create(
                slug=slug,
                defaults={"name": name, "icon": icon, "sort_order": sort_order},
            )
            cat_map[slug] = cat

        # 5. Seed realistic products (idempotent by slug)
        for spec in PRODUCTS:
            seller = seller_map[spec["seller_slug"]]
            category = cat_map[spec["category_slug"]]
            product, prod_created = Product.objects.get_or_create(
                slug=spec["slug"],
                defaults={
                    "seller": seller,
                    "category": category,
                    "title": spec["title"],
                    "description": spec["description"],
                    "price": spec["price"],
                    "status": Product.Status.PUBLISHED,
                    "is_normal": spec["is_normal"],
                    "is_student": spec["is_student"],
                    "is_secondhand": False,
                    "campus_zone": spec.get("campus_zone", ""),
                    "attributes": spec.get("attributes", {}),
                },
            )
            if prod_created:
                Inventory.objects.create(product=product, stock=spec["stock"])
                if spec.get("previous_price") is not None:
                    ProductPriceHistory.objects.create(
                        product=product,
                        old_price=None,
                        new_price=spec["previous_price"],
                        changed_by=seller.user,
                        reason="Initial listing price",
                    )
                    ProductPriceHistory.objects.create(
                        product=product,
                        old_price=spec["previous_price"],
                        new_price=spec["price"],
                        changed_by=seller.user,
                        reason="Launch discount",
                    )
                else:
                    ProductPriceHistory.objects.create(
                        product=product,
                        old_price=None,
                        new_price=spec["price"],
                        changed_by=seller.user,
                        reason="Initial listing price",
                    )
                summary["products_created"] += 1
            else:
                summary["products_existing"] += 1

        self.stdout.write(self.style.SUCCESS(f"Demo marketplace seeded: {summary}"))
