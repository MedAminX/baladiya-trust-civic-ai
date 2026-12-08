
from django.urls import path
from .consumers import DashboardConsumer

websocket_urlpatterns = [
    path(
        "ws/events/<int:municipality_id>/",
        DashboardConsumer.as_asgi(),
    ),
]
