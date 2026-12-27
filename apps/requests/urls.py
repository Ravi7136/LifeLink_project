from django.urls import path

from . import views

app_name = "requests"

urlpatterns = [
    path("", views.my_requests, name="list"),
    path("new/", views.create, name="create"),
    path("incoming/<int:org_pk>/", views.incoming, name="incoming"),
    # The reference is opaque and short, so it is the public handle for a
    # request. Visibility is checked on every lookup, never assumed from the URL.
    path("<str:reference>/", views.detail, name="detail"),
    path("<str:reference>/cancel/", views.cancel, name="cancel"),
    path("<str:reference>/act/<str:action>/", views.act, name="act"),
]
