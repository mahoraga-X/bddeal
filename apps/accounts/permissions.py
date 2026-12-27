"""Role-based access control decorators and helpers enforced server-side."""

from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied

from apps.accounts.models import Role, SellerProfile


def require_roles(*role_codes: str):
    """Require authenticated user with at least one active role in role_codes."""

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if request.user.is_superuser and Role.Code.ADMIN in role_codes:
                return view_func(request, *args, **kwargs)
            if not any(request.user.has_role(code) for code in role_codes):
                raise PermissionDenied("You do not have permission to access this resource.")
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator


def require_approved_seller(view_func):
    """Require authenticated seller whose SellerProfile is approved."""

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not request.user.has_role(Role.Code.SELLER):
            raise PermissionDenied("Seller role required.")
        seller = getattr(request.user, "seller_profile", None)
        if not seller or seller.verification_status != SellerProfile.VerificationStatus.APPROVED:
            raise PermissionDenied(
                "Your seller account must be approved before performing this action."
            )
        return view_func(request, *args, **kwargs)

    return _wrapped


def require_verified_student(view_func):
    """Require authenticated user with active Student role and valid StudentProfile."""

    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not request.user.has_role(Role.Code.STUDENT):
            raise PermissionDenied("Active student role required.")
        profile = getattr(request.user, "student_profile", None)
        if not profile or not profile.is_currently_verified:
            raise PermissionDenied("Verified, unexpired student status is required.")
        return view_func(request, *args, **kwargs)

    return _wrapped


def require_admin(view_func):
    """Require administrator role or superuser."""
    return require_roles(Role.Code.ADMIN)(view_func)
