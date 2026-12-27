from django.contrib import admin

from apps.catalog.models import BloodComponent, BloodGroup


@admin.register(BloodGroup)
class BloodGroupAdmin(admin.ModelAdmin):
    list_display = ("code",)


@admin.register(BloodComponent)
class BloodComponentAdmin(admin.ModelAdmin):
    list_display = ("name", "description")
