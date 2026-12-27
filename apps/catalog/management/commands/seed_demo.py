"""Seed reference data plus a demo dataset.

Idempotent - safe to run repeatedly. Reference data (blood groups, components)
is required by the schema; the organizations, inventory and accounts exist so
the public pages have real rows and a reviewer can walk all four roles.

AD-13: coordinates are written here, once, at write time. Nothing geocodes on a
page view. The lat/lng below are real city-centre locations for the named areas;
the organizations themselves are fictional.
"""

import random
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.catalog.models import BloodComponent, BloodGroup
from apps.core.enums import (
    MembershipStatus,
    OrgRole,
    OrgType,
    RequestStatus,
    Role,
    VerificationStatus,
)
from apps.inventory.models import InventoryRecord
from apps.organizations.models import Organization, OrganizationMember
from apps.requests.models import BloodRequest
from apps.requests.services import change_status, create_request

# Demo logins, for walking a reviewer through the four roles. Obvious, shared and
# documented on purpose - this is a POC seed, never a deployment fixture.
DEMO_PASSWORD = "lifelink-demo-2026"

# AD-19: ASCII hyphen-minus U+002D only. Never the typographic minus U+2212.
BLOOD_GROUPS = ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"]

COMPONENTS = [
    ("Whole Blood", "Unseparated blood as collected from a donor"),
    ("Packed Red Cells", "Red cells with most plasma removed"),
    ("Platelets", "Platelet concentrate"),
    ("Fresh Frozen Plasma", "Plasma frozen soon after collection"),
    ("Cryoprecipitate", "Clotting-factor concentrate from thawed plasma"),
]

# name, address, city, lat, lng, phone, verification
BLOOD_BANKS = [
    ("City Central Blood Bank", "Nampally", "Hyderabad", 17.387140, 78.491684, "+91 40 1234 5678", VerificationStatus.VERIFIED),
    ("Deccan Red Cross Centre", "Gachibowli", "Hyderabad", 17.440810, 78.348915, "+91 40 2233 4455", VerificationStatus.VERIFIED),
    ("Charminar Community Blood Bank", "Charminar", "Hyderabad", 17.361600, 78.474600, "+91 40 5566 7788", VerificationStatus.VERIFIED),
    ("Pune Lifeline Blood Centre", "Shivajinagar", "Pune", 18.530230, 73.847300, "+91 20 4455 6677", VerificationStatus.VERIFIED),
    ("Bengaluru Metro Blood Bank", "Jayanagar", "Bengaluru", 12.925450, 77.593360, "+91 80 7788 9900", VerificationStatus.VERIFIED),
    ("Chennai Coastal Blood Services", "T. Nagar", "Chennai", 13.040560, 80.233200, "+91 44 3344 5566", VerificationStatus.VERIFIED),
    # Deliberately unverified: it must not appear on any public page. The search
    # and detail tests assert exactly that.
    ("Unverified Pilot Blood Bank", "Kukatpally", "Hyderabad", 17.484700, 78.411700, "+91 40 0000 0000", VerificationStatus.PENDING),
]

HOSPITALS = [
    ("St. Anne General Hospital", "Banjara Hills", "Hyderabad", 17.414480, 78.437660, "+91 40 8765 4321"),
    ("Pune Civil Hospital", "Sassoon Road", "Pune", 18.527300, 73.874300, "+91 20 1122 3344"),
]


class Command(BaseCommand):
    help = "Seed blood groups, components, demo organizations, inventory and accounts."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset-inventory",
            action="store_true",
            help="Delete existing inventory rows before seeding fresh ones.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        # A fixed seed keeps quantities and staleness stable between runs, so a
        # screenshot taken today still matches the data tomorrow.
        rng = random.Random(20261129)

        for code in BLOOD_GROUPS:
            BloodGroup.objects.get_or_create(code=code)
        self.stdout.write(f"Blood groups: {BloodGroup.objects.count()}")

        for name, description in COMPONENTS:
            BloodComponent.objects.update_or_create(
                name=name, defaults={"description": description}
            )
        self.stdout.write(f"Components: {BloodComponent.objects.count()}")

        banks = []
        for name, address, city, lat, lng, phone, status in BLOOD_BANKS:
            bank, _ = Organization.objects.update_or_create(
                name=name,
                defaults={
                    "org_type": OrgType.BLOOD_BANK,
                    "address": address,
                    "city": city,
                    "latitude": lat,
                    "longitude": lng,
                    "contact_number": phone,
                    "verification_status": status,
                },
            )
            banks.append(bank)

        hospitals = []
        for name, address, city, lat, lng, phone in HOSPITALS:
            hospital, _ = Organization.objects.update_or_create(
                name=name,
                defaults={
                    "org_type": OrgType.HOSPITAL,
                    "address": address,
                    "city": city,
                    "latitude": lat,
                    "longitude": lng,
                    "contact_number": phone,
                    "verification_status": VerificationStatus.VERIFIED,
                },
            )
            hospitals.append(hospital)

        verified = sum(1 for b in banks if b.verification_status == VerificationStatus.VERIFIED)
        self.stdout.write(
            f"Blood banks: {len(banks)} ({verified} verified, {len(banks) - verified} pending)"
        )
        self.stdout.write(f"Hospitals: {len(hospitals)}")

        if options["reset_inventory"]:
            deleted, _ = InventoryRecord.objects.all().delete()
            self.stdout.write(f"Cleared {deleted} inventory rows.")

        self._seed_inventory(banks, rng)
        self._seed_users(banks[0], hospitals[0])
        self._seed_requests(banks[0], hospitals[0])
        self.stdout.write(self.style.SUCCESS("Seed complete."))

    def _seed_inventory(self, banks, rng):
        """Spread quantities and ages so the staleness rule is visible on screen.

        last_updated_at is auto_now, so it cannot be set on save - it is written
        back with a queryset update afterwards. Without a spread of ages the
        'stale' badge never appears and AD-11 looks like decoration.
        """
        groups = list(BloodGroup.objects.all())
        stocked_components = BloodComponent.objects.filter(
            name__in=["Packed Red Cells", "Platelets", "Whole Blood"]
        )
        now = timezone.now()
        ages_hours = [1, 3, 8, 20, 30, 50, 96]
        rows = 0

        for bank in banks:
            for component in stocked_components:
                for group in groups:
                    # Not every bank records every combination - a sparse table
                    # is the honest shape of this data.
                    if rng.random() < 0.3:
                        continue
                    record, _ = InventoryRecord.objects.update_or_create(
                        organization=bank,
                        blood_group=group,
                        component=component,
                        defaults={"recorded_quantity": rng.choice([0, 0, 2, 3, 5, 8, 12, 18])},
                    )
                    InventoryRecord.objects.filter(pk=record.pk).update(
                        last_updated_at=now - timedelta(hours=rng.choice(ages_hours))
                    )
                    rows += 1

        stale_cutoff = now - timedelta(hours=24)
        stale = InventoryRecord.objects.filter(last_updated_at__lt=stale_cutoff).count()
        self.stdout.write(f"Inventory rows: {rows} ({stale} older than 24h, shown as stale)")

    def _seed_users(self, blood_bank, hospital):
        """One account per role, each already a member where membership applies."""
        people = [
            ("donor@lifelink.demo", "Deepa Donor", Role.DONOR, None),
            ("hospital@lifelink.demo", "Hari Hospital", Role.HOSPITAL_STAFF, hospital),
            ("bank@lifelink.demo", "Bhavya Bank", Role.BLOOD_BANK_STAFF, blood_bank),
            ("admin@lifelink.demo", "Asha Admin", Role.ADMIN, None),
        ]
        for email, name, role, organization in people:
            user = User.objects.filter(email=email).first()
            if user is None:
                user = User.objects.create_user(
                    email=email, password=DEMO_PASSWORD, full_name=name, role=role
                )
                if role == Role.ADMIN:
                    user.is_staff = True
                    user.is_superuser = True
                    user.save(update_fields=["is_staff", "is_superuser"])
            if organization is not None:
                OrganizationMember.objects.get_or_create(
                    user=user,
                    organization=organization,
                    defaults={
                        "org_role": OrgRole.MANAGER,
                        "membership_status": MembershipStatus.ACTIVE,
                    },
                )
        self.stdout.write(f"Accounts: {User.objects.count()}")
        self.stdout.write(f"Demo password for all seeded accounts: {DEMO_PASSWORD}")

    def _seed_requests(self, blood_bank, hospital):
        """A request in each status, so every dashboard has something on it.

        Built through the service layer rather than with bulk inserts, so each
        one carries a real history written the same way the application writes
        it (AD-12). Skipped entirely if any request already exists, to stay
        idempotent without having to reconcile statuses.
        """
        if BloodRequest.objects.exists():
            self.stdout.write(
                f"Requests: {BloodRequest.objects.count()} (left alone)"
            )
            return

        donor = User.objects.get(email="donor@lifelink.demo")
        hospital_staff = User.objects.get(email="hospital@lifelink.demo")
        bank_staff = User.objects.get(email="bank@lifelink.demo")
        packed = BloodComponent.objects.get(name="Packed Red Cells")
        platelets = BloodComponent.objects.get(name="Platelets")
        o_neg = BloodGroup.objects.get(code="O-")
        a_pos = BloodGroup.objects.get(code="A+")
        b_pos = BloodGroup.objects.get(code="B+")

        # Waiting on the blood bank.
        create_request(
            requester_user=donor, blood_group=o_neg, component=packed,
            requested_quantity=2, location="Casualty, St. Anne General Hospital",
            fulfilling_organization=blood_bank,
            notes="Road accident, needed urgently.",
        )

        # Acknowledged but not yet fulfilled - the state that must never read
        # as an allocation.
        acknowledged = create_request(
            requester_user=hospital_staff, blood_group=a_pos, component=packed,
            requested_quantity=4, location="Ward 9, St. Anne General Hospital",
            requester_organization=hospital, fulfilling_organization=blood_bank,
            notes="Scheduled surgery on Thursday.",
        )
        change_status(
            blood_request=acknowledged, new_status=RequestStatus.ACKNOWLEDGED,
            user=bank_staff, remarks="Stock confirmed, collection on Wednesday.",
        )

        # Closed, so the history has something to show.
        fulfilled = create_request(
            requester_user=hospital_staff, blood_group=b_pos, component=platelets,
            requested_quantity=1, location="Day care, St. Anne General Hospital",
            requester_organization=hospital, fulfilling_organization=blood_bank,
        )
        change_status(
            blood_request=fulfilled, new_status=RequestStatus.ACKNOWLEDGED,
            user=bank_staff,
        )
        change_status(
            blood_request=fulfilled, new_status=RequestStatus.FULFILLED,
            user=bank_staff, remarks="Collected by hospital porter.",
        )

        # Raised by an individual with no blood bank chosen yet.
        create_request(
            requester_user=donor, blood_group=o_neg, component=platelets,
            requested_quantity=1, location="Gachibowli, Hyderabad",
            notes="Ringing around; not routed to a bank yet.",
        )

        self.stdout.write(
            f"Requests: {BloodRequest.objects.count()} "
            f"(statuses: {', '.join(sorted(set(BloodRequest.objects.values_list('status', flat=True))))})"
        )
