from django.db import models


class BloodGroup(models.Model):
    """Reference data. AD-19: codes are ASCII and immutable.

    The sign in A-, B-, AB-, O- is the ASCII hyphen-minus U+002D, never the
    typographic minus U+2212. A mismatch here silently breaks every lookup.
    """

    code = models.CharField(max_length=3, unique=True)

    class Meta:
        db_table = "blood_groups"
        ordering = ["code"]

    def __str__(self):
        return self.code


class BloodComponent(models.Model):
    name = models.CharField(max_length=50, unique=True)
    description = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = "blood_components"
        ordering = ["name"]

    def __str__(self):
        return self.name
