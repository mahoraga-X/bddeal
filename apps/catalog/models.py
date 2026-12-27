"""Product catalog, unified multi-marketplace views, inventory, price history, and wishlists."""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedModel


class Category(TimeStampedModel):
    """Hierarchical product category."""

    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=140, unique=True)
    parent = models.ForeignKey(
        "self",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="subcategories",
    )
    icon = models.CharField(max_length=64, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "categories"
        verbose_name_plural = "categories"
        ordering = ["sort_order", "name"]

    def __str__(self) -> str:
        return self.name


class Product(TimeStampedModel):
    """Single canonical product record exposed across Normal, Student, and/or Second-Hand views."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"
        UNPUBLISHED = "unpublished", "Unpublished"
        ARCHIVED = "archived", "Archived"

    seller = models.ForeignKey(
        "accounts.SellerProfile",
        on_delete=models.PROTECT,
        related_name="products",
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="products",
    )
    title = models.CharField(max_length=220)
    slug = models.SlugField(max_length=240, unique=True)
    description = models.TextField()
    price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )
    archived_at = models.DateTimeField(null=True, blank=True)

    # Marketplace visibility flags (same record, single stock count)
    is_normal = models.BooleanField(default=True, db_index=True)
    is_student = models.BooleanField(default=False, db_index=True)
    is_secondhand = models.BooleanField(default=False, db_index=True)

    # Campus / student optional zone label (populated from seller/listing data, not hardcoded rules)
    campus_zone = models.CharField(max_length=100, blank=True)

    # "Sell it again" link for second-hand relistings bought on BDeal
    relisted_from_order_item = models.ForeignKey(
        "orders.OrderItem",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="relisted_products",
    )

    attributes = models.JSONField(default=dict, blank=True)
    low_stock_threshold = models.PositiveIntegerField(default=5)
    rating_avg = models.DecimalField(max_digits=3, decimal_places=2, default=Decimal("0.00"))
    review_count = models.PositiveIntegerField(default=0)
    sales_count = models.PositiveIntegerField(default=0, db_index=True)

    class Meta:
        db_table = "products"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(price__gte=0), name="chk_product_price_nonneg"),
        ]
        indexes = [
            models.Index(fields=["status", "is_normal"]),
            models.Index(fields=["status", "is_student"]),
            models.Index(fields=["status", "is_secondhand"]),
            models.Index(fields=["category", "status"]),
            models.Index(fields=["seller", "status"]),
            models.Index(fields=["price"]),
        ]

    def __str__(self) -> str:
        return self.title


class ProductVariant(TimeStampedModel):
    """Optional SKU variant (e.g., size or color) for a product."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    sku = models.CharField(max_length=80, unique=True)
    name = models.CharField(max_length=120)
    price_override = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    attributes = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "product_variants"
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.product.title} - {self.name}"


class ProductImage(TimeStampedModel):
    """Product gallery image stored via configured storage backend."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="images")
    image = models.ImageField(upload_to="products/")
    alt_text = models.CharField(max_length=200, blank=True)
    is_primary = models.BooleanField(default=False)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "product_images"
        ordering = ["-is_primary", "sort_order", "id"]

    def __str__(self) -> str:
        return f"Image for {self.product.title}"


class Inventory(TimeStampedModel):
    """Authoritative stock counter; supports row locks and non-negative check constraints."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="inventory_records")
    variant = models.OneToOneField(
        ProductVariant,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="inventory",
    )
    stock = models.PositiveIntegerField(default=0)
    reserved_stock = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "inventory"
        constraints = [
            models.CheckConstraint(condition=Q(stock__gte=0), name="chk_inventory_stock_nonneg"),
            models.CheckConstraint(
                condition=Q(reserved_stock__gte=0),
                name="chk_inventory_reserved_nonneg",
            ),
            models.UniqueConstraint(
                fields=["product"],
                condition=Q(variant__isnull=True),
                name="uq_inventory_product_default",
            ),
        ]

    def __str__(self) -> str:
        label = self.variant.name if self.variant else "Default"
        return f"{self.product.title} ({label}): {self.available_stock} avail"

    @property
    def available_stock(self) -> int:
        return max(0, self.stock - self.reserved_stock)


class ProductPriceHistory(models.Model):
    """Append-only price change ledger backing the price history graph and real discounts."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="price_history")
    variant = models.ForeignKey(
        ProductVariant,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="price_history",
    )
    old_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    new_price = models.DecimalField(max_digits=12, decimal_places=2)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="price_changes",
    )
    reason = models.CharField(max_length=160, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "product_price_history"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["product", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.product.title}: {self.old_price} -> {self.new_price}"


class WishlistItem(TimeStampedModel):
    """Saved wishlist item with price snapshot for price-drop alerts."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="wishlist_items",
    )
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="wishlisted_by")
    price_when_added = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        db_table = "wishlists"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "product"], name="uq_wishlist_user_product"),
        ]

    def __str__(self) -> str:
        return f"{self.user.email} -> {self.product.title}"


class RecentlyViewed(models.Model):
    """Recently viewed product history per user (used for recommendations & CX)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="recently_viewed",
    )
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="viewed_by")
    viewed_at = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        db_table = "recently_viewed"
        ordering = ["-viewed_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "product"], name="uq_recently_viewed"),
        ]


class FlashSale(TimeStampedModel):
    """Server-validated time-bounded flash sale campaign."""

    title = models.CharField(max_length=160)
    starts_at = models.DateTimeField(db_index=True)
    ends_at = models.DateTimeField(db_index=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "flash_sales"
        ordering = ["-starts_at"]

    def __str__(self) -> str:
        return self.title


class FlashSaleItem(models.Model):
    """Product discount entry inside a FlashSale campaign."""

    flash_sale = models.ForeignKey(FlashSale, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="flash_sale_items")
    sale_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )

    class Meta:
        db_table = "flash_sale_items"
        constraints = [
            models.UniqueConstraint(fields=["flash_sale", "product"], name="uq_flash_sale_product"),
        ]
