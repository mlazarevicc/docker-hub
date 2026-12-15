import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models


# Harbor uses the Docker registry reference grammar for repository paths.
NAME_COMPONENT_PATTERN = r"\A[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*\Z"
MAX_REPOSITORY_PATH_LENGTH = 255


class Visibility(models.TextChoices):
    PUBLIC = "PUBLIC", "Public"
    PRIVATE = "PRIVATE", "Private"


class Repository(models.Model):
    name = models.CharField(
        max_length=MAX_REPOSITORY_PATH_LENGTH,
        validators=[
            RegexValidator(
                NAME_COMPONENT_PATTERN,
                "Start and end with a lowercase letter or digit. "
                "Separate groups with hyphens, one or two underscores, or a dot.",
            )
        ],
    )
    description = models.TextField(blank=True)
    visibility = models.CharField(max_length=7, choices=Visibility.choices, default=Visibility.PUBLIC)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="repositories",
        blank=True,
        null=True,
    )
    is_official = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(is_official=True, owner__isnull=True)
                    | models.Q(is_official=False, owner__isnull=False)
                ),
                name="repository_owner_matches_official_status",
            ),
            models.CheckConstraint(
                condition=models.Q(name__regex=NAME_COMPONENT_PATTERN),
                name="repository_valid_name",
            ),
            models.UniqueConstraint(fields=["owner", "name"], name="repository_unique_owner_name"),
            models.UniqueConstraint(
                fields=["name"],
                condition=models.Q(is_official=True),
                name="repository_unique_official_name",
            ),
        ]

    def clean(self):
        super().clean()
        if self.is_official == (self.owner_id is not None):
            raise ValidationError(
                "A personal repository requires an owner and an official repository has no owner."
            )
        if self.owner_id is not None:
            if not re.fullmatch(NAME_COMPONENT_PATTERN, self.owner.username):
                raise ValidationError(
                    "Your username cannot be used as a registry namespace."
                )
            if len(self.full_name) > MAX_REPOSITORY_PATH_LENGTH:
                raise ValidationError(
                    {"name": "The full repository name cannot exceed 255 characters."}
                )

    @property
    def full_name(self):
        if self.owner_id is None:
            return self.name
        return f"{self.owner.username}/{self.name}"

    def __str__(self):
        return self.full_name


class Star(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="repository_stars",
    )
    repository = models.ForeignKey(
        Repository,
        on_delete=models.CASCADE,
        related_name="stars",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "repository"],
                name="star_unique_user_repository",
            ),
        ]


class Tag(models.Model):
    repository = models.ForeignKey(
        Repository, on_delete=models.CASCADE, related_name="tags"
    )
    name = models.CharField(max_length=128)
    digest = models.CharField(max_length=255, blank=True, null=True)
    size = models.PositiveBigIntegerField(blank=True, null=True)
    pushed_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["repository", "name"], name="tag_unique_repository_name"
            ),
        ]
