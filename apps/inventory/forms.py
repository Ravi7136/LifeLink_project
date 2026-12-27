from django import forms

from apps.catalog.models import BloodComponent, BloodGroup


class AvailabilitySearchForm(forms.Form):
    """A GET form, so a search is a shareable URL and works without JavaScript.

    Choices come from the database rather than free text: a parameter that must
    match a reference code is validated against the reference table, never
    interpolated hopefully into a query.
    """

    blood_group = forms.ChoiceField(required=False, label="Blood group")
    component = forms.ChoiceField(required=False, label="Component")
    city = forms.CharField(required=False, max_length=100, label="City")
    include_zero = forms.BooleanField(
        required=False, label="Include blood banks recording zero"
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["blood_group"].choices = [("", "Any group")] + [
            (c, c) for c in BloodGroup.objects.values_list("code", flat=True)
        ]
        self.fields["component"].choices = [("", "Any component")] + [
            (n, n) for n in BloodComponent.objects.values_list("name", flat=True)
        ]

    def criteria(self) -> dict:
        """Cleaned criteria, safe to hand to the selector. An invalid form
        yields empty criteria rather than a crash - a bad query string on a
        public page should show everything, not an error page."""
        if not self.is_valid():
            return {}
        return {
            "blood_group": self.cleaned_data.get("blood_group", ""),
            "component": self.cleaned_data.get("component", ""),
            "city": self.cleaned_data.get("city", ""),
            "include_zero": self.cleaned_data.get("include_zero", False),
        }


class InventoryRowForm(forms.Form):
    """Add or replace one (group, component) row for a blood bank.

    The organization is never a form field - it comes from the URL and is
    membership-checked in the view. A posted organization id would be a way to
    write to someone else's blood bank.
    """

    blood_group = forms.ModelChoiceField(
        queryset=BloodGroup.objects.all(), label="Blood group"
    )
    component = forms.ModelChoiceField(
        queryset=BloodComponent.objects.all(), label="Component"
    )
    recorded_quantity = forms.IntegerField(min_value=0, label="Units held")


class QuantityForm(forms.Form):
    """The inline per-row editor. Quantity only - the row identifies the rest."""

    recorded_quantity = forms.IntegerField(
        min_value=0,
        widget=forms.NumberInput(attrs={"class": "qty", "min": 0, "step": 1}),
    )
