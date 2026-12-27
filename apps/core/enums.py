"""One status vocabulary for the whole project (AD-17).

Every module imports these. Nothing redefines a status string inline.
"""

from django.db import models


class Role(models.TextChoices):
    DONOR = "donor", "Donor"
    HOSPITAL_STAFF = "hospital_staff", "Hospital staff"
    BLOOD_BANK_STAFF = "blood_bank_staff", "Blood bank staff"
    ADMIN = "admin", "Administrator"


class AccountStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    SUSPENDED = "suspended", "Suspended"


class OrgType(models.TextChoices):
    HOSPITAL = "hospital", "Hospital"
    BLOOD_BANK = "blood_bank", "Blood bank"


class OrgRole(models.TextChoices):
    STAFF = "staff", "Staff"
    MANAGER = "manager", "Manager"


class MembershipStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    REVOKED = "revoked", "Revoked"


class VerificationStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    VERIFIED = "verified", "Verified"
    REJECTED = "rejected", "Rejected"


class Unit(models.TextChoices):
    """AD-18: quantity has one canonical representation - whole units."""

    UNITS = "units", "Units"


class RequestStatus(models.TextChoices):
    SUBMITTED = "submitted", "Submitted"
    ACKNOWLEDGED = "acknowledged", "Acknowledged"
    FULFILLED = "fulfilled", "Fulfilled"
    DECLINED = "declined", "Declined"
    CANCELLED = "cancelled", "Cancelled"


# AD-17: the single transition table. One owner, one source of truth.
ALLOWED_TRANSITIONS: dict[str, tuple[str, ...]] = {
    RequestStatus.SUBMITTED: (
        RequestStatus.ACKNOWLEDGED,
        RequestStatus.DECLINED,
        RequestStatus.CANCELLED,
    ),
    RequestStatus.ACKNOWLEDGED: (
        RequestStatus.FULFILLED,
        RequestStatus.DECLINED,
        RequestStatus.CANCELLED,
    ),
    RequestStatus.FULFILLED: (),
    RequestStatus.DECLINED: (),
    RequestStatus.CANCELLED: (),
}


def can_transition(current: str, new: str) -> bool:
    return new in ALLOWED_TRANSITIONS.get(current, ())
