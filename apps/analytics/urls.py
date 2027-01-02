"""URL routes for Seller Dashboard, Inventory Management, and Admin Governance."""

from django.urls import path

from apps.analytics import views

app_name = "analytics"

urlpatterns = [
    path("seller/dashboard/", views.seller_dashboard_view, name="seller_dashboard"),
    path("seller/dashboard/data/", views.seller_dashboard_data_api, name="seller_dashboard_data"),
    path("seller/inventory/", views.seller_inventory_view, name="seller_inventory"),
    path("seller/inventory/data/", views.seller_inventory_data_api, name="seller_inventory_data"),
    path(
        "seller/inventory/<int:product_id>/stock/",
        views.seller_inventory_update_stock_api,
        name="seller_inventory_update_stock",
    ),
    path("admin-panel/", views.admin_dashboard_view, name="admin_dashboard"),
    path(
        "admin-panel/sellers/<int:seller_id>/status/",
        views.admin_seller_status_view,
        name="admin_seller_status",
    ),
    path(
        "admin-panel/students/<int:user_id>/verify/",
        views.admin_student_verify_view,
        name="admin_student_verify",
    ),
    path(
        "admin-panel/refunds/<int:refund_id>/review/",
        views.admin_refund_review_view,
        name="admin_refund_review",
    ),
    path(
        "admin-panel/products/<int:product_id>/moderate/",
        views.admin_product_moderate_view,
        name="admin_product_moderate",
    ),
    path(
        "admin-panel/commission/",
        views.admin_commission_update_view,
        name="admin_commission_update",
    ),
    path(
        "admin-panel/suspended-orders/<int:sub_order_id>/resolve/",
        views.admin_suspended_order_resolve_view,
        name="admin_suspended_order_resolve",
    ),
]
