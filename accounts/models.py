from django.contrib.auth.models import AbstractUser, UserManager as DjangoUserManager
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.db.models.functions import Lower


BOOTSTRAP_USERNAME = "superadmin"
USERNAME_PATTERN = r"\A[a-z0-9-]+\Z"


class UserRole(models.TextChoices):
    USER = "USER", "User"
    ADMIN = "ADMIN", "Admin"
    SUPER_ADMIN = "SUPER_ADMIN", "Super admin"


class PublisherBadge(models.TextChoices):
    VERIFIED_PUBLISHER = "VERIFIED_PUBLISHER", "Verified Publisher"
    SPONSORED_OSS = "SPONSORED_OSS", "Sponsored OSS"


class UserManager(DjangoUserManager):
    def _create_user_object(self, username, email, password, **extra_fields):
        if not username:
            raise ValueError("The username must be set.")
        user = self.model(
            username=self.model.normalize_username(username),
            email=self.normalize_email(email) if email else None,
            **extra_fields,
        )
        user.set_password(password)
        return user


class User(AbstractUser):
    username = models.CharField(
        max_length=150,
        unique=True,
        validators=[
            RegexValidator(
                regex=USERNAME_PATTERN,
                message="Enter only lowercase letters, digits, and hyphens.",
            )
        ],
    )
    email = models.EmailField(blank=True, null=True, unique=True)
    REQUIRED_FIELDS = []
    objects = UserManager()

    role = models.CharField(max_length=11, choices=UserRole.choices, default=UserRole.USER)
    badge = models.CharField(
        max_length=18, choices=PublisherBadge.choices, blank=True, null=True, default=None
    )
    must_change_password = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                Lower("email"),
                name="accounts_user_email_ci_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(username__regex=USERNAME_PATTERN),
                name="accounts_user_valid_username",
            ),
            models.CheckConstraint(
                condition=~models.Q(username=BOOTSTRAP_USERNAME) | models.Q(role=UserRole.SUPER_ADMIN),
                name="accounts_user_reserved_bootstrap_username",
            )
        ]

    def clean(self):
        super().clean()
        self.username = self.normalize_username(self.username)
        if self.username == BOOTSTRAP_USERNAME and not self.is_superadmin_role:
            raise ValidationError({"username": "This username is reserved for the bootstrap account."})

    @property
    def is_admin_role(self):
        return self.role == UserRole.ADMIN or self.is_superadmin_role

    @property
    def is_superadmin_role(self):
        return self.role == UserRole.SUPER_ADMIN
