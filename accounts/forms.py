from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.forms import PasswordChangeForm as DjangoPasswordChangeForm
from django.core.exceptions import ValidationError


class LoginForm(AuthenticationForm):
    """Username/password login form with one generic failure message.

    The same text is used for an unknown username, a wrong password and an
    inactive account, so the response never reveals whether a username exists.
    """

    error_messages = {
        "invalid_login": "Invalid username or password.",
        "inactive": "Invalid username or password.",
    }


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
