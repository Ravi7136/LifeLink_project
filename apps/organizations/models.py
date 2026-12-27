from django.conf import settings
from django.db import models

from apps.core.enums import MembershipStatus, OrgRole, OrgType, VerificationStatus


class Organization(models.Model):
    name = models.CharField(max_length=200)
    org_type = models.CharField(max_length=20, choices=OrgType.choices)
    address = models.TextField(blank=True)
    city = models.CharField(max_length=100, db_index=True)
    # AD-13: geocoded once at write time, never per page view.
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    contact_number = models.CharField(max_length=20, blank=True)
    # AD-20: one owner, one source of truth. Written only by the verification
    # workflow in this module - no other app assigns to this field.
    verification_status = models.CharField(
        max_length=20,
        choices=VerificationStatus.choices,
        default=VerificationStatus.PENDING,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "organizations"
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def is_mappable(self) -> bool:
        return self.latitude is not None and self.longitude is not None


class OrganizationMember(models.Model):
    """Lets several staff share one blood bank or hospital."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships"
    )
    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="members"
    )
    org_role = models.CharField(
        max_length=20, choices=OrgRole.choices, default=OrgRole.STAFF
    )
    membership_status = models.CharField(
        max_length=20,
        choices=MembershipStatus.choices,
        default=MembershipStatus.ACTIVE,
    )

    class Meta:
        db_table = "organization_members"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "organization"], name="uniq_member_per_org"
            )
        ]

    def __str__(self):
        return f"{self.user.email} @ {self.organization.name}"


class OrganizationVerification(models.Model):
    """Admin decisions. Append-only - rows are never updated or deleted."""

    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="verification_events"
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="verifications_made",
    )
    verification_status = models.CharField(
        max_length=20, choices=VerificationStatus.choices
    )
    reviewed_at = models.DateTimeField(auto_now_add=True)
    remarks = models.TextField(blank=True)

    class Meta:
        db_table = "organization_verification"
        ordering = ["-reviewed_at"]
