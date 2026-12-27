from django.contrib import admin

from apps.requests.models import BloodRequest, RequestStatusHistory


class StatusHistoryInline(admin.TabularInline):
    model = RequestStatusHistory
    extra = 0
    readonly_fields = ("previous_status", "new_status", "changed_by", "changed_at", "remarks")
    can_delete = False


@admin.register(BloodRequest)
class BloodRequestAdmin(admin.ModelAdmin):
    list_display = (
        "reference",
        "blood_group",
        "component",
        "requested_quantity",
        "status",
        "requester_organization",
        "fulfilling_organization",
        "created_at",
    )
    list_filter = ("status", "blood_group", "component")
    search_fields = ("reference", "location")
    readonly_fields = ("reference", "created_at", "updated_at")
    inlines = [StatusHistoryInline]
