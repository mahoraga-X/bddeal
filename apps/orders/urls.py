"""URL routes for cart, wishlist, comparison, checkout, payments, orders, handover, and reviews."""

from django.urls import path

from apps.orders import views

app_name = "orders"

urlpatterns = [
    path("cart/", views.cart_detail_view, name="cart_detail"),
    path("cart/add/<int:product_id>/", views.cart_add_view, name="cart_add"),
    path("cart/update/<int:item_id>/", views.cart_update_view, name="cart_update"),
    path("cart/remove/<int:item_id>/", views.cart_remove_view, name="cart_remove"),
    path("wishlist/", views.wishlist_view, name="wishlist"),
    path("wishlist/toggle/<int:product_id>/", views.wishlist_toggle_view, name="wishlist_toggle"),
    path("compare/", views.compare_view, name="compare"),
    path("compare/toggle/<int:product_id>/", views.compare_toggle_view, name="compare_toggle"),
    path("checkout/", views.checkout_view, name="checkout"),
    path(
        "payments/gateway/<str:order_number>/", views.payment_gateway_view, name="payment_gateway"
    ),
    path("payments/webhook/<str:provider>/", views.payment_webhook_view, name="payment_webhook"),
    path("orders/", views.order_list_view, name="order_list"),
    path("orders/<str:sub_order_number>/", views.order_detail_view, name="order_detail"),
    path(
        "orders/<str:sub_order_number>/handover/",
        views.customer_generate_handover_view,
        name="customer_generate_handover",
    ),
    path(
        "orders/<str:sub_order_number>/cancel/",
        views.customer_cancel_suborder_view,
        name="customer_cancel_suborder",
    ),
    path(
        "orders/<str:sub_order_number>/refund/",
        views.customer_refund_request_view,
        name="customer_refund_request",
    ),
    path(
        "orders/items/<int:item_id>/relist/", views.relist_order_item_view, name="relist_order_item"
    ),
    path("seller/orders/", views.seller_order_list_view, name="seller_order_list"),
    path(
        "seller/orders/<str:sub_order_number>/",
        views.seller_order_detail_view,
        name="seller_order_detail",
    ),
    path("products/<slug:slug>/review/", views.submit_review_view, name="submit_review"),
]
