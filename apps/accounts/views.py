"""Authentication, registration, multi-role onboarding, and profile management views."""

from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from apps.accounts.forms import (
    AddressForm,
    CustomerRegistrationForm,
    LoginForm,
    ProfileUpdateForm,
    SellerApplicationForm,
    StudentStatusRequestForm,
)
from apps.accounts.models import (
    Address,
    CustomerProfile,
    Role,
    SellerProfile,
    StudentProfile,
    User,
    UserRole,
)
from apps.core.security import rate_limit, record_audit_log
from apps.orders.services import merge_guest_cart_into_user


def _unique_seller_slug(store_name: str) -> str:
    base = slugify(store_name) or "seller-store"
    slug = base
    counter = 1
    while SellerProfile.objects.filter(slug=slug).exists():
        counter += 1
        slug = f"{base}-{counter}"
    return slug


@rate_limit("login", limit=20, window_seconds=300)
def login_view(request):
    """Authenticate user via email/password and merge any guest session cart."""
    if request.user.is_authenticated:
        return redirect("catalog:home")
    old_session_key = request.session.session_key
    form = LoginForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.cleaned_data["user"]
        login(request, user)
        if old_session_key:
            merge_guest_cart_into_user(old_session_key, user)
        messages.success(request, f"Welcome back, {user.full_name}.")
        next_url = request.GET.get("next") or request.POST.get("next")
        if next_url and next_url.startswith("/"):
            return redirect(next_url)
        return redirect("catalog:home")
    return render(request, "accounts/login.html", {"form": form, "active_nav": "profile"})


@require_POST
def logout_view(request):
    """Terminate user session cleanly."""
    logout(request)
    messages.info(request, "You have been signed out.")
    return redirect("catalog:home")


@rate_limit("register", limit=15, window_seconds=300)
def register_customer(request):
    """Register a new customer account with Customer role and CustomerProfile."""
    if request.user.is_authenticated:
        return redirect("accounts:profile")
    old_session_key = request.session.session_key
    form = CustomerRegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user = User.objects.create_user(
                email=form.cleaned_data["email"],
                password=form.cleaned_data["password"],
                full_name=form.cleaned_data["full_name"],
            )
            customer_role, _ = Role.objects.get_or_create(
                code=Role.Code.CUSTOMER,
                defaults={"name": "Customer"},
            )
            UserRole.objects.get_or_create(user=user, role=customer_role)
            CustomerProfile.objects.create(
                user=user,
                phone=form.cleaned_data.get("phone", ""),
                notification_preferences={
                    "price_drops": True,
                    "order_updates": True,
                    "abandoned_cart": True,
                },
            )
        login(request, user)
        if old_session_key:
            merge_guest_cart_into_user(old_session_key, user)
        messages.success(request, "Account created. Welcome to BDeal!")
        return redirect("catalog:home")
    return render(request, "accounts/register.html", {"form": form, "active_nav": "profile"})


@rate_limit("register_seller", limit=10, window_seconds=300)
def register_seller(request):
    """Register a new seller or add a Seller profile (pending approval) to an existing account."""
    existing_user = request.user if request.user.is_authenticated else None
    if existing_user and hasattr(existing_user, "seller_profile"):
        messages.info(request, "Your account already has a seller profile.")
        return redirect("analytics:seller_dashboard")

    form = SellerApplicationForm(request.POST or None, user=existing_user)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            if existing_user:
                user = existing_user
            else:
                user = User.objects.create_user(
                    email=form.cleaned_data["email"],
                    password=form.cleaned_data["password"],
                    full_name=form.cleaned_data["full_name"],
                )
                customer_role, _ = Role.objects.get_or_create(
                    code=Role.Code.CUSTOMER,
                    defaults={"name": "Customer"},
                )
                UserRole.objects.get_or_create(user=user, role=customer_role)
                CustomerProfile.objects.get_or_create(user=user)

            seller_role, _ = Role.objects.get_or_create(
                code=Role.Code.SELLER,
                defaults={"name": "Seller"},
            )
            UserRole.objects.get_or_create(user=user, role=seller_role)
            seller = SellerProfile.objects.create(
                user=user,
                store_name=form.cleaned_data["store_name"],
                slug=_unique_seller_slug(form.cleaned_data["store_name"]),
                description=form.cleaned_data.get("description", ""),
                verification_status=SellerProfile.VerificationStatus.PENDING,
            )
            record_audit_log(
                actor=user,
                action="seller.application_submitted",
                target_type="SellerProfile",
                target_id=seller.id,
                metadata={"store_name": seller.store_name},
                request=request,
            )
        if not existing_user:
            login(request, user)
        messages.success(
            request,
            "Seller application submitted! You can publish products once an administrator approves your store.",
        )
        return redirect("accounts:profile")
    return render(
        request,
        "accounts/register_seller.html",
        {"form": form, "active_nav": "profile"},
    )


@login_required
def profile_view(request):
    """View and edit profile, notification preferences, addresses, and role statuses."""
    customer_profile, _ = CustomerProfile.objects.get_or_create(user=request.user)
    prefs = customer_profile.notification_preferences or {}

    if request.method == "POST" and request.POST.get("action") == "update_profile":
        form = ProfileUpdateForm(request.POST)
        if form.is_valid():
            request.user.full_name = form.cleaned_data["full_name"]
            request.user.save(update_fields=["full_name", "updated_at"])
            customer_profile.phone = form.cleaned_data.get("phone", "")
            customer_profile.notification_preferences = {
                "price_drops": form.cleaned_data.get("notify_price_drops", False),
                "order_updates": form.cleaned_data.get("notify_order_updates", False),
                "abandoned_cart": form.cleaned_data.get("notify_abandoned_cart", False),
            }
            customer_profile.save()
            messages.success(request, "Profile updated.")
            return redirect("accounts:profile")
    else:
        form = ProfileUpdateForm(
            initial={
                "full_name": request.user.full_name,
                "phone": customer_profile.phone,
                "notify_price_drops": prefs.get("price_drops", True),
                "notify_order_updates": prefs.get("order_updates", True),
                "notify_abandoned_cart": prefs.get("abandoned_cart", True),
            }
        )

    address_form = AddressForm()
    student_profile = getattr(request.user, "student_profile", None)
    student_form = StudentStatusRequestForm(instance=student_profile)
    seller_profile = getattr(request.user, "seller_profile", None)

    return render(
        request,
        "accounts/profile.html",
        {
            "form": form,
            "address_form": address_form,
            "student_form": student_form,
            "addresses": request.user.addresses.all(),
            "student_profile": student_profile,
            "seller_profile": seller_profile,
            "active_roles": request.user.active_role_codes(),
            "active_nav": "profile",
        },
    )


@login_required
@require_POST
def address_create(request):
    """Add a shipping or campus pickup address."""
    form = AddressForm(request.POST)
    if form.is_valid():
        with transaction.atomic():
            addr = form.save(commit=False)
            addr.user = request.user
            if addr.is_default:
                Address.objects.filter(user=request.user, is_default=True).update(is_default=False)
            addr.save()
        messages.success(request, "Address saved.")
    else:
        messages.error(request, "Please check the address fields and try again.")
    return redirect("accounts:profile")


@login_required
@require_POST
def address_delete(request, address_id: int):
    """Delete an address owned by the signed-in user."""
    addr = get_object_or_404(Address, id=address_id, user=request.user)
    addr.delete()
    messages.info(request, "Address removed.")
    return redirect("accounts:profile")


@login_required
@require_POST
def student_status_request(request):
    """Submit or update a Student status application for admin verification."""
    student_profile = getattr(request.user, "student_profile", None)
    form = StudentStatusRequestForm(request.POST, instance=student_profile)
    if form.is_valid():
        profile = form.save(commit=False)
        profile.user = request.user
        profile.status = StudentProfile.Status.PENDING
        profile.save()
        messages.success(
            request,
            "Student verification request submitted for administrator review.",
        )
    else:
        messages.error(request, "Please provide valid university details.")
    return redirect("accounts:profile")
