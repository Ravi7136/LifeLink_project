from django.contrib import admin

from apps.inventory.models import InventoryRecord


@admin.register(InventoryRecord)
class InventoryRecordAdmin(admin.ModelAdmin):
    list_display = (
        "organization",
        "blood_group",
        "component",
        "recorded_quantity",
        "last_updated_at",
        "is_stale",
    )
    list_filter = ("organization", "blood_group", "component")
    readonly_fields = ("last_updated_at",)
