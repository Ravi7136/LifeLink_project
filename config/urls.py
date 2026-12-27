from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("apps.accounts.urls")),
    path("blood-banks/", include("apps.organizations.urls")),
    path("inventory/", include("apps.inventory.urls")),
    path("requests/", include("apps.requests.urls")),
    path("assistant/", include("apps.assistant.urls")),
    path("", include("apps.core.urls")),
]
