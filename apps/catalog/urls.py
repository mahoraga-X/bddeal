"""Catalog and seller product management URL routes."""

from django.urls import path

from apps.catalog import views

app_name = "catalog"

urlpatterns = [
    path("", views.home_view, name="home"),
    path("products/", views.product_list_view, name="product_list"),
    path("student/", views.student_marketplace_view, name="student_marketplace"),
    path("secondhand/", views.secondhand_marketplace_view, name="secondhand_marketplace"),
    path("deals/", views.deals_view, name="deals"),
    path("products/<slug:slug>/", views.product_detail_view, name="product_detail"),
    path("sellers/<slug:slug>/", views.seller_storefront_view, name="seller_storefront"),
    path("seller/products/", views.seller_product_list, name="seller_product_list"),
    path("seller/products/new/", views.seller_product_create, name="seller_product_create"),
    path(
        "seller/products/<int:product_id>/edit/",
        views.seller_product_edit,
        name="seller_product_edit",
    ),
    path(
        "seller/products/<int:product_id>/status/",
        views.seller_product_status,
        name="seller_product_status",
    ),
]
