from django import forms
from django.contrib.auth.forms import (
    AuthenticationForm,
    PasswordChangeForm as DjangoPasswordChangeForm,
    UserCreationForm,
)
from django.core.exceptions import ValidationError

from .models import PublisherBadge, User, UserRole


EMAIL_ALREADY_EXISTS_ERROR = "An account with this email address already exists."


def _validate_unique_email(email, instance=None):
    email = email.strip()
    existing_users = User.objects.filter(email__iexact=email)
    if instance is not None and instance.pk is not None:
        existing_users = existing_users.exclude(pk=instance.pk)
    if existing_users.exists():
        raise ValidationError(EMAIL_ALREADY_EXISTS_ERROR)
    return email


class LoginForm(AuthenticationForm):
    """Username/password login form with one generic failure message.

    The same text is used for an unknown username, a wrong password and an
    inactive account, so the response never reveals whether a username exists.
    """

    error_messages = {
        "invalid_login": "Invalid username or password.",
        "inactive": "Invalid username or password.",
    }


class RegistrationForm(UserCreationForm):
    email = forms.EmailField(max_length=254)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")

    def clean_email(self):
        return _validate_unique_email(self.cleaned_data["email"])

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = UserRole.USER
        user.badge = None
        if commit:
            user.save()
        return user


class AdministratorCreationForm(UserCreationForm):
    email = forms.EmailField(max_length=254)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")

    def clean_email(self):
        return _validate_unique_email(self.cleaned_data["email"])

    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data["email"]
        user.role = UserRole.ADMIN
        user.badge = None
        user.must_change_password = True
        if commit:
            user.save()
        return user


class UserProfileForm(forms.ModelForm):
    email = forms.EmailField(max_length=254)

    class Meta:
        model = User
        fields = ("email",)

    def clean_email(self):
        return _validate_unique_email(self.cleaned_data["email"], self.instance)


class BadgeAssignmentForm(forms.Form):
    badge = forms.ChoiceField(
        choices=(("", "None"), *PublisherBadge.choices),
        required=False,
    )


class PasswordChangeForm(DjangoPasswordChangeForm):
    def save(self, commit=True):
        user = super().save(commit=False)
        user.must_change_password = False
        if commit:
            user.save()
        return user

    def clean(self):
        cleaned_data = super().clean()
        old_password = cleaned_data.get("old_password")
        new_password = cleaned_data.get("new_password1")
        if old_password and new_password and old_password == new_password:
            self.add_error(
                "new_password1",
                ValidationError(
                    "Your new password must be different from your current password."
                ),
            )
        return cleaned_data
