"""Messaging, offers, wanted board, and notification URL routes."""

from django.urls import path

from apps.messaging import views

app_name = "messaging"

urlpatterns = [
    path("messages/", views.inbox_view, name="inbox"),
    path("messages/start/", views.start_conversation_view, name="start_conversation"),
    path("messages/<int:conv_id>/", views.conversation_detail_view, name="conversation_detail"),
    path("messages/<int:conv_id>/poll/", views.conversation_poll_view, name="conversation_poll"),
    path(
        "messages/<int:conv_id>/report/", views.report_conversation_view, name="report_conversation"
    ),
    path("messages/<int:conv_id>/offer/", views.create_price_offer_view, name="create_price_offer"),
    path(
        "messages/offers/<int:offer_id>/respond/",
        views.respond_price_offer_view,
        name="respond_price_offer",
    ),
    path("wanted/", views.wanted_board_view, name="wanted_board"),
    path("wanted/<int:wanted_id>/respond/", views.wanted_respond_view, name="wanted_respond"),
    path("wanted/<int:wanted_id>/close/", views.wanted_close_view, name="wanted_close"),
    path("notifications/", views.notifications_view, name="notifications"),
    path(
        "notifications/<int:notif_id>/read/", views.notification_read_view, name="notification_read"
    ),
    path(
        "notifications/read-all/", views.notifications_read_all_view, name="notifications_read_all"
    ),
]
