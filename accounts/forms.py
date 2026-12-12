from django.contrib.auth.forms import AuthenticationForm


class LoginForm(AuthenticationForm):
    """Username/password login form with one generic failure message.

    The same text is used for an unknown username, a wrong password and an
    inactive account, so the response never reveals whether a username exists.
    """

    error_messages = {
        "invalid_login": "Invalid username or password.",
        "inactive": "Invalid username or password.",
    }
