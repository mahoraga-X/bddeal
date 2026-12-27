"""AI Shopping Assistant URL routes."""

from django.urls import path

from apps.assistant import views

app_name = "assistant"

urlpatterns = [
    path("assistant/", views.assistant_chat_view, name="chat"),
]
