from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import ValidationError
from django.contrib.auth.password_validation import validate_password

from apps.core.enums import OrgType, Role
from apps.core.permissions import STAFF_ROLE_ORG_TYPE
from apps.organizations.models import Organization

# The admin role is deliberately absent: an account that can approve
# organizations must never be self-assignable at registration. Admins are
# created with `manage.py createsuperuser`.
REGISTERABLE_ROLES = [
    (Role.DONOR, "Donor - I want to donate or find blood"),
    (Role.HOSPITAL_STAFF, "Hospital staff - I raise requests for patients"),
    (Role.BLOOD_BANK_STAFF, "Blood bank staff - I manage inventory"),
]


class RegistrationForm(forms.Form):
    full_name = forms.CharField(max_length=150)
    email = forms.EmailField()
    contact_number = forms.CharField(max_length=20, required=False)
    role = forms.ChoiceField(choices=REGISTERABLE_ROLES, initial=Role.DONOR)
    organization = forms.ModelChoiceField(
        queryset=Organization.objects.all(),
        required=False,
        help_text="Required for hospital and blood bank staff.",
    )
    password1 = forms.CharField(label="Password", widget=forms.PasswordInput)
    password2 = forms.CharField(label="Confirm password", widget=forms.PasswordInput)

    def clean_email(self):
        from apps.accounts.models import User

        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("An account with this email already exists.")
        return email

    def clean_password2(self):
        p1 = self.cleaned_data.get("password1")
        p2 = self.cleaned_data.get("password2")
        if p1 and p2 and p1 != p2:
            raise ValidationError("The two passwords do not match.")
        validate_password(p2)
        return p2

    def clean(self):
        cleaned = super().clean()
        role = cleaned.get("role")
        org = cleaned.get("organization")
        required_type = STAFF_ROLE_ORG_TYPE.get(role)

        if required_type is not None:
            if org is None:
                self.add_error("organization", "Choose the organization you work for.")
            elif org.org_type != required_type:
                label = OrgType(required_type).label.lower()
                self.add_error("organization", f"Choose {'a' if label[0] not in 'aeiou' else 'an'} {label}.")
        elif org is not None:
            # A donor has no organization. Silently drop it rather than storing a
            # membership that no permission check would ever honour.
            cleaned["organization"] = None
        return cleaned


class EmailLoginForm(AuthenticationForm):
    """AuthenticationForm keyed on email, since USERNAME_FIELD is email."""

    username = forms.EmailField(label="Email")
