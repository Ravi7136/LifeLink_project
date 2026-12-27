from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("register/", views.register, name="register"),
    path("login/", views.LifeLinkLoginView.as_view(), name="login"),
    path("logout/", views.LifeLinkLogoutView.as_view(), name="logout"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("dashboard/donor/", views.donor_dashboard, name="donor_dashboard"),
    path("dashboard/hospital/", views.hospital_dashboard, name="hospital_dashboard"),
    path(
        "dashboard/blood-bank/",
        views.blood_bank_dashboard,
        name="blood_bank_dashboard",
    ),
    path("dashboard/admin/", views.admin_dashboard, name="admin_dashboard"),
]
