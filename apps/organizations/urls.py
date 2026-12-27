from django.urls import path

from . import views

app_name = "organizations"

urlpatterns = [
    path("", views.blood_bank_list, name="blood_bank_list"),
    path("map/", views.blood_bank_map, name="blood_bank_map"),
    path("<int:pk>/", views.blood_bank_detail, name="blood_bank_detail"),
]
