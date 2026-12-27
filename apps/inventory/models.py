from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.catalog.models import BloodComponent, BloodGroup
from apps.core.enums import Unit
from apps.organizations.models import Organization


class InventoryRecord(models.Model):
    """A blood bank's own record of what it holds.

    AD-11 is the rule this table exists to serve: a recorded quantity is not a
    confirmed availability. last_updated_at is load-bearing, and every surface
    showing recorded_quantity must also show its age. Read is_stale rather than
    inventing a freshness rule at the call site.
    """

    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name="inventory"
    )
    blood_group = models.ForeignKey(BloodGroup, on_delete=models.PROTECT)
    component = models.ForeignKey(BloodComponent, on_delete=models.PROTECT)
    recorded_quantity = models.PositiveIntegerField(default=0)
    unit = models.CharField(max_length=10, choices=Unit.choices, default=Unit.UNITS)
    last_updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )

    class Meta:
        db_table = "inventory"
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "blood_group", "component"],
                name="uniq_inventory_per_org_group_component",
            )
        ]
        ordering = ["organization__name", "blood_group__code"]

    def __str__(self):
        return (
            f"{self.organization.name}: {self.blood_group.code} "
            f"{self.component.name} = {self.recorded_quantity}"
        )

    @property
    def age(self) -> timedelta:
        return timezone.now() - self.last_updated_at

    @property
    def is_stale(self) -> bool:
        return self.age > timedelta(hours=settings.INVENTORY_STALENESS_HOURS)
