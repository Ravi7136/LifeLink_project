from django import forms
from django.utils import timezone

from apps.catalog.models import BloodComponent, BloodGroup
from apps.core.enums import OrgType, Role, VerificationStatus
from apps.core.permissions import organizations_of
from apps.organizations.models import Organization


class BloodRequestForm(forms.Form):
    """Raise a blood request.

    The requester is never a form field - it is the signed-in user. The
    organization choices are narrowed to what this user may act for, and the
    service layer re-checks that narrowing, because a select element is only a
    suggestion.
    """

    blood_group = forms.ModelChoiceField(
        queryset=BloodGroup.objects.all(), label="Blood group"
    )
    component = forms.ModelChoiceField(
        queryset=BloodComponent.objects.all(), label="Component"
    )
    requested_quantity = forms.IntegerField(min_value=1, label="Units needed")
    location = forms.CharField(
        max_length=200,
        label="Where the blood is needed",
        help_text="Hospital, ward or area. This is shown to the blood bank you ask.",
    )
    required_by = forms.DateField(
        required=False,
        label="Needed by",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    requester_organization = forms.ModelChoiceField(
        queryset=Organization.objects.none(),
        required=False,
        label="Raising on behalf of",
    )
    fulfilling_organization = forms.ModelChoiceField(
        queryset=Organization.objects.none(),
        required=False,
        label="Ask a specific blood bank",
        help_text="Leave blank to raise it unrouted and contact banks yourself.",
    )
    notes = forms.CharField(
        required=False, widget=forms.Textarea(attrs={"rows": 3}), label="Notes"
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

        self.fields["fulfilling_organization"].queryset = Organization.objects.filter(
            org_type=OrgType.BLOOD_BANK,
            verification_status=VerificationStatus.VERIFIED,
        )

        hospitals = (
            organizations_of(user, OrgType.HOSPITAL)
            if user is not None
            else Organization.objects.none()
        )
        self.fields["requester_organization"].queryset = hospitals

        # An individual donor or patient has no organization to raise on behalf
        # of, so the field is removed rather than shown empty and confusing.
        if user is None or user.role != Role.HOSPITAL_STAFF:
            del self.fields["requester_organization"]

    def clean_required_by(self):
        required_by = self.cleaned_data.get("required_by")
        if required_by and required_by < timezone.localdate():
            raise forms.ValidationError("That date is in the past.")
        return required_by

    def clean(self):
        cleaned = super().clean()
        if (
            self.user is not None
            and self.user.role == Role.HOSPITAL_STAFF
            and not cleaned.get("requester_organization")
        ):
            self.add_error(
                "requester_organization",
                "Choose which of your hospitals this request is for.",
            )
        return cleaned


class StatusChangeForm(forms.Form):
    """Remarks accompanying a status change. The target status comes from the
    URL, so it can be checked against the transition table before anything is
    written."""

    remarks = forms.CharField(
        required=False, widget=forms.Textarea(attrs={"rows": 2}), label="Remarks"
    )
