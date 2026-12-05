from django.contrib import admin
from django.urls import include, path
from strawberry.django.views import AsyncGraphQLView
from tunisovereign_core.schema_graphql import schema

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("tunisovereign_core.urls")),
    path("graphql/", AsyncGraphQLView.as_view(schema=schema)),
]