import secrets

from django.conf import settings
from django.db import models

from apps.catalog.models import BloodComponent, BloodGroup
from apps.core.enums import RequestStatus, Unit
from apps.organizations.models import Organization


def new_reference() -> str:
    """An opaque reference, never a guessable sequence.

    Requests are looked up by reference, so a predictable id would expose other
    people's requests to anyone who can count.
    """
    return f"LL-{secrets.token_hex(4).upper()}"


class BloodRequest(models.Model):
    """AD-16: the requester and the fulfiller are two different fields.

    requester_organization NULL means an individual patient raised it.
    fulfilling_organization NULL means it has not been routed yet. Collapsing
    these into one column makes "who asked" and "who answered" unanswerable.

    AD-11: a submitted request is never rendered as an allocation.
    """

    reference = models.CharField(max_length=20, unique=True, default=new_reference)
    requester_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="blood_requests"
    )
    requester_organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="requests_raised",
    )
    fulfilling_organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="requests_received",
    )
    blood_group = models.ForeignKey(BloodGroup, on_delete=models.PROTECT)
    component = models.ForeignKey(BloodComponent, on_delete=models.PROTECT)
    requested_quantity = models.PositiveIntegerField()
    unit = models.CharField(max_length=10, choices=Unit.choices, default=Unit.UNITS)
    location = models.CharField(max_length=200)
    required_by = models.DateField(null=True, blank=True)
    status = models.CharField(
        max_length=20, choices=RequestStatus.choices, default=RequestStatus.SUBMITTED
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "blood_requests"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.reference} ({self.get_status_display()})"


class RequestStatusHistory(models.Model):
    """AD-12: written in the same transaction as the status change it records.

    Never write this table on its own - use the service function that does both,
    or the history and the request will disagree.
    """

    request = models.ForeignKey(
        BloodRequest, on_delete=models.CASCADE, related_name="status_history"
    )
    previous_status = models.CharField(
        max_length=20, choices=RequestStatus.choices, blank=True
    )
    new_status = models.CharField(max_length=20, choices=RequestStatus.choices)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    changed_at = models.DateTimeField(auto_now_add=True)
    remarks = models.TextField(blank=True)

    class Meta:
        db_table = "request_status_history"
        ordering = ["changed_at"]
        verbose_name_plural = "request status history"
