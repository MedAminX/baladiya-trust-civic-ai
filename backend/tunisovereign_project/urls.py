
from django.contrib import admin
from django.urls import include, path
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from strawberry.django.views import AsyncGraphQLView
from tunisovereign_core.schema_graphql import schema


graphql_view = AsyncGraphQLView.as_view(schema=schema)

protected_graphql_view = csrf_protect(graphql_view)


@csrf_exempt
async def graphql_endpoint(request):

    authorization = request.headers.get("Authorization", "")

    if authorization.startswith("Bearer "):
        return await graphql_view(request)

    return await protected_graphql_view(request)


urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("tunisovereign_core.urls")),
    path("graphql/", graphql_endpoint),
]
