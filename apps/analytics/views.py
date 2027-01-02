"""Seller Dashboard, Inventory Management, and Admin Governance views."""

from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.models import Role, SellerProfile, StudentProfile, UserRole
from apps.accounts.permissions import require_admin, require_approved_seller
from apps.analytics.services import (
    build_admin_dashboard_data,
    build_seller_dashboard_payload,
    build_seller_inventory_payload,
)
from apps.catalog.models import Product
from apps.catalog.services import get_or_create_default_inventory, sync_student_listings_on_expiry
from apps.core.models import AuditLog, PlatformSetting
from apps.core.security import record_audit_log
from apps.messaging.models import Notification
from apps.orders.models import RefundRequest, SellerCommission, SellerOrder
from apps.orders.services import cancel_seller_suborder


@require_approved_seller
def seller_dashboard_view(request):
    """Seller Center Dashboard page shell (hydrates via JSON endpoint)."""
    seller = request.user.seller_profile
    initial_range = request.GET.get("range", "30d")
    if initial_range not in {"7d", "30d", "90d", "12m"}:
        initial_range = "30d"
    return render(
        request,
        "analytics/seller_dashboard.html",
        {
            "seller": seller,
            "initial_range": initial_range,
            "seller_nav": "dashboard",
            "active_nav": "seller",
        },
    )


@require_approved_seller
def seller_dashboard_data_api(request):
    """JSON API for Seller Center Dashboard scoped strictly to signed-in seller."""
    seller = request.user.seller_profile
    range_key = request.GET.get("range", "30d")
    granularity = request.GET.get("granularity")
    payload = build_seller_dashboard_payload(seller, range_key=range_key, granularity=granularity)
    return JsonResponse(payload)


@require_approved_seller
def seller_inventory_view(request):
    """Seller Center Inventory page shell (hydrates via JSON endpoint)."""
    seller = request.user.seller_profile
    initial_filter = (request.GET.get("filter") or "").strip().lower()
    if initial_filter not in {"", "low", "out", "slow"}:
        initial_filter = ""
    return render(
        request,
        "analytics/seller_inventory.html",
        {
            "seller": seller,
            "initial_filter": initial_filter,
            "seller_nav": "inventory",
            "active_nav": "seller",
        },
    )


@require_approved_seller
def seller_inventory_data_api(request):
    """JSON API for Seller Center Inventory with global filter, search, and pagination."""
    seller = request.user.seller_profile
    stock_filter = request.GET.get("filter", "")
    query = request.GET.get("q", "")
    try:
        page_num = max(1, int(request.GET.get("page", 1)))
    except ValueError:
        page_num = 1
    payload = build_seller_inventory_payload(
        seller,
        stock_filter=stock_filter,
        query=query,
        page_num=page_num,
        per_page=10,
    )
    return JsonResponse(payload)


@require_approved_seller
@require_POST
def seller_inventory_update_stock_api(request, product_id: int):
    """Inline stock update endpoint scoped to signed-in seller; respects reserved stock."""
    seller = request.user.seller_profile
    product = get_object_or_404(Product, id=product_id)
    if product.seller_id != seller.id:
        return JsonResponse({"error": "You can only update your own products."}, status=403)
    try:
        new_stock = int(request.POST.get("stock", ""))
        if new_stock < 0:
            raise ValueError("negative")
    except ValueError:
        return JsonResponse({"error": "Stock must be a non-negative integer."}, status=400)

    inv = get_or_create_default_inventory(product)
    if new_stock < inv.reserved_stock:
        return JsonResponse(
            {"error": f"Stock cannot be below reserved units ({inv.reserved_stock})."},
            status=400,
        )
    old_stock = inv.stock
    inv.stock = new_stock
    inv.save(update_fields=["stock", "updated_at"])
    record_audit_log(
        actor=request.user,
        action="inventory.stock_updated",
        target_type="Product",
        target_id=product.id,
        metadata={"old_stock": old_stock, "new_stock": new_stock},
        request=request,
    )
    return JsonResponse({"ok": True, "product_id": product.id, "stock": inv.available_stock})


@require_admin
def admin_dashboard_view(request):
    """Platform-wide governance dashboard for Administrators."""
    data = build_admin_dashboard_data()
    audit_logs = AuditLog.objects.select_related("actor")[:30]
    default_setting = PlatformSetting.objects.filter(key="commission").first()
    return render(
        request,
        "analytics/admin_dashboard.html",
        {
            "data": data,
            "audit_logs": audit_logs,
            "default_commission": default_setting.default_commission_rate
            if default_setting
            else Decimal("10.00"),
            "active_nav": "admin",
        },
    )


@require_admin
@require_POST
def admin_seller_status_view(request, seller_id: int):
    """Approve, reject, suspend, or reactivate a seller; handle open orders on suspension."""
    seller = get_object_or_404(SellerProfile.objects.select_related("user"), id=seller_id)
    new_status = request.POST.get("status")
    allowed = {
        SellerProfile.VerificationStatus.APPROVED,
        SellerProfile.VerificationStatus.REJECTED,
        SellerProfile.VerificationStatus.SUSPENDED,
    }
    if new_status not in allowed:
        messages.error(request, "Invalid seller status.")
        return redirect("analytics:admin_dashboard")

    seller.verification_status = new_status
    seller.reviewed_by = request.user
    seller.reviewed_at = timezone.now()
    seller.rejection_reason = (request.POST.get("reason") or "").strip()
    seller.save()

    if new_status == SellerProfile.VerificationStatus.SUSPENDED:
        Product.objects.filter(seller=seller, status=Product.Status.PUBLISHED).update(
            status=Product.Status.UNPUBLISHED
        )
        SellerOrder.objects.filter(seller=seller).exclude(
            status__in=[SellerOrder.Status.DELIVERED, SellerOrder.Status.CANCELLED]
        ).update(flagged_suspended_seller=True)

    Notification.objects.create(
        user=seller.user,
        kind=Notification.Kind.SELLER_APPROVAL,
        title=f"Seller status updated: {seller.get_verification_status_display()}",
        body=seller.rejection_reason or f"Your store '{seller.store_name}' is now {new_status}.",
        link_url="/seller/dashboard/" if new_status == "approved" else "/profile/",
    )
    record_audit_log(
        actor=request.user,
        action=f"admin.seller_{new_status}",
        target_type="SellerProfile",
        target_id=seller.id,
        metadata={"reason": seller.rejection_reason},
        request=request,
    )
    messages.success(request, f"Seller '{seller.store_name}' marked as {new_status}.")
    return redirect("analytics:admin_dashboard")


@require_admin
@require_POST
def admin_student_verify_view(request, user_id: int):
    """Approve or revoke Student status; automatically sync student listings on revocation."""
    target_user = get_object_or_404(StudentProfile, user_id=user_id).user
    profile = target_user.student_profile
    decision = request.POST.get("decision")
    student_role, _ = Role.objects.get_or_create(
        code=Role.Code.STUDENT, defaults={"name": "Student"}
    )

    if decision == "verify":
        profile.status = StudentProfile.Status.VERIFIED
        profile.verified_at = timezone.now()
        profile.verified_by = request.user
        profile.expires_at = timezone.now() + timezone.timedelta(days=365)
        profile.save()
        UserRole.objects.update_or_create(
            user=target_user,
            role=student_role,
            defaults={"is_active": True, "granted_by": request.user},
        )
        messages.success(request, f"Verified student status for {target_user.email}.")
    elif decision == "revoke":
        profile.status = StudentProfile.Status.REVOKED
        profile.save()
        UserRole.objects.filter(user=target_user, role=student_role).update(is_active=False)
        removed = sync_student_listings_on_expiry(target_user)
        messages.info(
            request,
            f"Revoked student status; moved {removed} listing(s) out of Student Marketplace.",
        )

    record_audit_log(
        actor=request.user,
        action=f"admin.student_{decision}",
        target_type="User",
        target_id=target_user.id,
        request=request,
    )
    return redirect("analytics:admin_dashboard")


@require_admin
@require_POST
def admin_refund_review_view(request, refund_id: int):
    """Approve or reject a customer refund request with commission reversal."""
    refund = get_object_or_404(
        RefundRequest.objects.select_related("seller_order", "seller_order__order", "requester"),
        id=refund_id,
    )
    decision = request.POST.get("decision")
    if decision == "approve":
        try:
            cancel_seller_suborder(
                refund.seller_order,
                actor=request.user,
                reason=f"Admin approved refund #{refund.id}",
            )
            refund.status = RefundRequest.Status.REFUNDED
            refund.approved_amount = refund.requested_amount
            refund.reviewed_by = request.user
            refund.save()
        except ValidationError:
            refund.status = RefundRequest.Status.APPROVED
            refund.approved_amount = refund.requested_amount
            refund.reviewed_by = request.user
            refund.save()
            if hasattr(refund.seller_order, "commission"):
                refund.seller_order.commission.status = SellerCommission.Status.REVERSED
                refund.seller_order.commission.save(update_fields=["status", "updated_at"])
        Notification.objects.create(
            user=refund.requester,
            kind=Notification.Kind.REFUND_UPDATE,
            title=f"Refund approved for {refund.seller_order.sub_order_number}",
            body=f"Amount: ৳{refund.requested_amount:,.2f}",
            link_url=f"/orders/{refund.seller_order.sub_order_number}/",
        )
        messages.success(request, "Refund approved.")
    elif decision == "reject":
        refund.status = RefundRequest.Status.REJECTED
        refund.reviewed_by = request.user
        refund.admin_note = (request.POST.get("admin_note") or "").strip()
        refund.save()
        Notification.objects.create(
            user=refund.requester,
            kind=Notification.Kind.REFUND_UPDATE,
            title=f"Refund update for {refund.seller_order.sub_order_number}",
            body=refund.admin_note or "Refund request was rejected after review.",
            link_url=f"/orders/{refund.seller_order.sub_order_number}/",
        )
        messages.info(request, "Refund rejected.")

    record_audit_log(
        actor=request.user,
        action=f"admin.refund_{decision}",
        target_type="RefundRequest",
        target_id=refund.id,
        request=request,
    )
    return redirect("analytics:admin_dashboard")


@require_admin
@require_POST
def admin_product_moderate_view(request, product_id: int):
    """Unpublish or archive a listing during moderation."""
    product = get_object_or_404(Product, id=product_id)
    action = request.POST.get("action")
    if action == "unpublish":
        product.status = Product.Status.UNPUBLISHED
    elif action == "archive":
        product.status = Product.Status.ARCHIVED
        product.archived_at = timezone.now()
    product.save()
    record_audit_log(
        actor=request.user,
        action=f"admin.product_{action}",
        target_type="Product",
        target_id=product.id,
        request=request,
    )
    messages.info(request, f"Product '{product.title}' updated ({product.status}).")
    return redirect("analytics:admin_dashboard")


@require_admin
@require_POST
def admin_commission_update_view(request):
    """Update default platform commission rate."""
    try:
        rate = Decimal(request.POST.get("rate", "10.00"))
        if rate < 0 or rate > 100:
            raise InvalidOperation()
    except InvalidOperation:
        messages.error(request, "Commission rate must be between 0 and 100.")
        return redirect("analytics:admin_dashboard")

    PlatformSetting.objects.update_or_create(
        key="commission",
        defaults={
            "default_commission_rate": rate,
            "description": "Default marketplace commission %",
        },
    )
    record_audit_log(
        actor=request.user,
        action="admin.commission_updated",
        target_type="PlatformSetting",
        target_id="commission",
        metadata={"rate": str(rate)},
        request=request,
    )
    messages.success(request, f"Default commission rate updated to {rate}%.")
    return redirect("analytics:admin_dashboard")


@require_admin
@require_POST
def admin_suspended_order_resolve_view(request, sub_order_id: int):
    """Resolve an open order belonging to a suspended seller (allow completion or cancel/refund)."""
    sub = get_object_or_404(SellerOrder, id=sub_order_id)
    decision = request.POST.get("decision")
    if decision == "allow":
        sub.flagged_suspended_seller = False
        sub.save(update_fields=["flagged_suspended_seller", "updated_at"])
        messages.success(request, f"Allowed completion of {sub.sub_order_number}.")
    elif decision == "cancel":
        cancel_seller_suborder(sub, actor=request.user, reason="Cancelled due to seller suspension")
        sub.flagged_suspended_seller = False
        sub.save(update_fields=["flagged_suspended_seller", "updated_at"])
        messages.info(request, f"Cancelled and refunded {sub.sub_order_number}.")
    record_audit_log(
        actor=request.user,
        action=f"admin.suspended_order_{decision}",
        target_type="SellerOrder",
        target_id=sub.id,
        request=request,
    )
    return redirect("analytics:admin_dashboard")
