from django.urls import path

from . import views

app_name = "inventory"

urlpatterns = [
    path("search/results/", views.search_results, name="search_results"),
    path("manage/<int:org_pk>/", views.manage_inventory, name="manage"),
    path("manage/<int:org_pk>/add/", views.add_row, name="add_row"),
    path("manage/<int:org_pk>/row/<int:pk>/", views.update_row, name="update_row"),
    path(
        "manage/<int:org_pk>/row/<int:pk>/remove/",
        views.remove_row,
        name="remove_row",
    ),
]
