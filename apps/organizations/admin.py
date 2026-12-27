from django.contrib import admin

from apps.organizations.models import (
    Organization,
    OrganizationMember,
    OrganizationVerification,
)


class MemberInline(admin.TabularInline):
    model = OrganizationMember
    extra = 0


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ("name", "org_type", "city", "verification_status", "is_mappable")
    list_filter = ("org_type", "verification_status", "city")
    search_fields = ("name", "city")
    inlines = [MemberInline]


@admin.register(OrganizationMember)
class OrganizationMemberAdmin(admin.ModelAdmin):
    list_display = ("user", "organization", "org_role", "membership_status")
    list_filter = ("org_role", "membership_status")


@admin.register(OrganizationVerification)
class OrganizationVerificationAdmin(admin.ModelAdmin):
    list_display = ("organization", "verification_status", "reviewed_by", "reviewed_at")
    list_filter = ("verification_status",)
