"""Buyer-seller messaging, second-hand offers, wanted board, and in-app notifications."""

from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from apps.core.models import TimeStampedModel


class Conversation(TimeStampedModel):
    """Buyer-seller (or reported support) conversation thread."""

    buyer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="buyer_conversations",
    )
    seller = models.ForeignKey(
        "accounts.SellerProfile",
        on_delete=models.CASCADE,
        related_name="seller_conversations",
    )
    product = models.ForeignKey(
        "catalog.Product",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="conversations",
    )
    seller_order = models.ForeignKey(
        "orders.SellerOrder",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="conversations",
    )
    is_reported = models.BooleanField(default=False, db_index=True)
    support_escalated = models.BooleanField(default=False, db_index=True)
    report_reason = models.TextField(blank=True)
    last_message_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        db_table = "conversations"
        ordering = ["-last_message_at", "-created_at"]
        indexes = [
            models.Index(fields=["buyer", "last_message_at"]),
            models.Index(fields=["seller", "last_message_at"]),
        ]

    def __str__(self) -> str:
        return f"Conversation({self.buyer.email} <-> {self.seller.store_name})"


class Message(TimeStampedModel):
    """Message inside a Conversation with off-platform contact/payment warning metadata."""

    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        related_name="messages",
    )
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="sent_messages",
    )
    body = models.TextField()
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)
    contains_off_platform_warning = models.BooleanField(default=False)

    class Meta:
        db_table = "messages"
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["conversation", "created_at"]),
        ]


class PriceOffer(TimeStampedModel):
    """Offer and counter-offer negotiation for second-hand listings."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        COUNTERED = "countered", "Countered"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"
        EXPIRED = "expired", "Expired"
        USED = "used", "Used"

    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        related_name="price_offers",
    )
    product = models.ForeignKey(
        "catalog.Product",
        on_delete=models.CASCADE,
        related_name="price_offers",
    )
    buyer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="price_offers",
    )
    proposed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="proposed_price_offers",
    )
    offered_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    accepted_expires_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        db_table = "price_offers"
        ordering = ["-created_at"]


class WantedRequest(TimeStampedModel):
    """User-posted request on the Wanted Board."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CLOSED = "closed", "Closed"

    requester = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="wanted_requests",
    )
    title = models.CharField(max_length=180)
    description = models.TextField()
    category = models.ForeignKey(
        "catalog.Category",
        on_delete=models.PROTECT,
        related_name="wanted_requests",
    )
    budget_max = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.OPEN,
        db_index=True,
    )

    class Meta:
        db_table = "wanted_requests"
        ordering = ["-created_at"]


class WantedResponse(TimeStampedModel):
    """Seller listing response to an open WantedRequest."""

    wanted_request = models.ForeignKey(
        WantedRequest,
        on_delete=models.CASCADE,
        related_name="responses",
    )
    seller = models.ForeignKey(
        "accounts.SellerProfile",
        on_delete=models.CASCADE,
        related_name="wanted_responses",
    )
    product = models.ForeignKey(
        "catalog.Product",
        on_delete=models.CASCADE,
        related_name="wanted_responses",
    )
    message = models.TextField(blank=True)

    class Meta:
        db_table = "wanted_responses"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["wanted_request", "product"],
                name="uq_wanted_request_product",
            ),
        ]


class Notification(TimeStampedModel):
    """In-app notification with read state and deep link."""

    class Kind(models.TextChoices):
        ORDER_UPDATE = "order_update", "Order Update"
        SELLER_APPROVAL = "seller_approval", "Seller Approval"
        NEW_MESSAGE = "new_message", "New Message"
        PRICE_DROP = "price_drop", "Price Drop"
        LOW_STOCK = "low_stock", "Low Stock"
        REFUND_UPDATE = "refund_update", "Refund Update"
        OFFER_UPDATE = "offer_update", "Offer Update"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    kind = models.CharField(max_length=32, choices=Kind.choices, db_index=True)
    title = models.CharField(max_length=160)
    body = models.TextField()
    link_url = models.CharField(max_length=300, blank=True)
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "notifications"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "is_read", "created_at"]),
        ]
