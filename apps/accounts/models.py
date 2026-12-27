"""Accounts, many-to-many roles, profiles, and addresses."""

from decimal import Decimal

from django.conf import settings
from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel


class UserManager(BaseUserManager):
    """Custom manager using email as the unique login identifier."""

    use_in_migrations = True

    def _create_user(self, email: str, password: str | None, **extra_fields):
        if not email:
            raise ValueError("Users must have an email address.")
        email = self.normalize_email(email).lower()
        user = self.model(email=email, **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_user(self, email: str, password: str | None = None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email: str, password: str, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)
        if not extra_fields.get("is_staff") or not extra_fields.get("is_superuser"):
            raise ValueError("Superuser must have is_staff=True and is_superuser=True.")
        user = self._create_user(email, password, **extra_fields)
        admin_role, _ = Role.objects.get_or_create(
            code=Role.Code.ADMIN,
            defaults={"name": "Administrator"},
        )
        UserRole.objects.get_or_create(user=user, role=admin_role, defaults={"is_active": True})
        return user


class Role(models.Model):
    """Platform role definition supporting many-to-many role assignments per user."""

    class Code(models.TextChoices):
        CUSTOMER = "customer", "Customer"
        STUDENT = "student", "Student"
        SELLER = "seller", "Seller"
        ADMIN = "admin", "Administrator"

    code = models.CharField(max_length=24, unique=True, choices=Code.choices)
    name = models.CharField(max_length=64)
    description = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = "roles"
        ordering = ["code"]

    def __str__(self) -> str:
        return self.name


class User(AbstractBaseUser, PermissionsMixin, TimeStampedModel):
    """Core user account; roles live in UserRole (many-to-many) rather than a single column."""

    email = models.EmailField(unique=True, max_length=255)
    full_name = models.CharField(max_length=150)
    avatar = models.ImageField(upload_to="avatars/", blank=True, null=True)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    roles = models.ManyToManyField(
        Role,
        through="UserRole",
        through_fields=("user", "role"),
        related_name="users",
    )
    flagged_for_review = models.BooleanField(default=False)
    flag_reason = models.CharField(max_length=255, blank=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    objects = UserManager()

    class Meta:
        db_table = "users"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.email

    def has_role(self, role_code: str) -> bool:
        """Return True if the user currently holds an active assignment for role_code."""
        if role_code == Role.Code.ADMIN and self.is_superuser:
            return True
        return self.user_roles.filter(role__code=role_code, is_active=True).exists()

    def active_role_codes(self) -> list[str]:
        """Return active role codes held by this account."""
        codes = list(self.user_roles.filter(is_active=True).values_list("role__code", flat=True))
        if self.is_superuser and Role.Code.ADMIN not in codes:
            codes.append(Role.Code.ADMIN)
        return codes


class UserRole(models.Model):
    """Many-to-many membership linking a User to one or more Roles."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="user_roles")
    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="user_roles")
    is_active = models.BooleanField(default=True, db_index=True)
    granted_at = models.DateTimeField(default=timezone.now)
    granted_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="granted_roles",
    )

    class Meta:
        db_table = "user_roles"
        constraints = [
            models.UniqueConstraint(fields=["user", "role"], name="uq_user_role"),
        ]
        indexes = [
            models.Index(fields=["user", "is_active"]),
        ]

    def __str__(self) -> str:
        return f"{self.user.email} -> {self.role.code}"


class CustomerProfile(TimeStampedModel):
    """Customer-specific preferences and contact details."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="customer_profile",
    )
    phone = models.CharField(max_length=32, blank=True)
    notification_preferences = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "customer_profiles"

    def __str__(self) -> str:
        return f"CustomerProfile({self.user.email})"


class StudentProfile(TimeStampedModel):
    """Student status metadata; eligibility/verification rules remain configurable."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        VERIFIED = "verified", "Verified"
        EXPIRED = "expired", "Expired"
        REVOKED = "revoked", "Revoked"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="student_profile",
    )
    university_name = models.CharField(max_length=160, blank=True)
    university_email = models.EmailField(max_length=255, blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="verified_students",
    )

    class Meta:
        db_table = "student_profiles"

    def __str__(self) -> str:
        return f"StudentProfile({self.user.email}, {self.status})"

    @property
    def is_currently_verified(self) -> bool:
        if self.status != self.Status.VERIFIED:
            return False
        return not (self.expires_at and self.expires_at <= timezone.now())


class SellerProfile(TimeStampedModel):
    """Seller storefront profile with server-enforced verification lifecycle."""

    class VerificationStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        SUSPENDED = "suspended", "Suspended"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="seller_profile",
    )
    store_name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=160, unique=True)
    description = models.TextField(blank=True)
    logo = models.ImageField(upload_to="seller_logos/", blank=True, null=True)
    verification_status = models.CharField(
        max_length=20,
        choices=VerificationStatus.choices,
        default=VerificationStatus.PENDING,
        db_index=True,
    )
    commission_rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.00")), MaxValueValidator(Decimal("100.00"))],
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_sellers",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)

    class Meta:
        db_table = "seller_profiles"
        ordering = ["store_name"]

    def __str__(self) -> str:
        return f"{self.store_name} ({self.verification_status})"

    @property
    def is_approved(self) -> bool:
        return self.verification_status == self.VerificationStatus.APPROVED


class Address(TimeStampedModel):
    """Saved shipping or campus pickup addresses for a user."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="addresses",
    )
    label = models.CharField(max_length=60, default="Home")
    recipient_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=32)
    line1 = models.CharField(max_length=255)
    line2 = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=24, blank=True)
    country = models.CharField(max_length=80, default="Bangladesh")
    campus_zone = models.CharField(max_length=100, blank=True)
    is_default = models.BooleanField(default=False)

    class Meta:
        db_table = "addresses"
        ordering = ["-is_default", "-created_at"]
        indexes = [
            models.Index(fields=["user", "is_default"]),
        ]

    def __str__(self) -> str:
        return f"{self.label}: {self.line1}, {self.city}"
