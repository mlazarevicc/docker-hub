from django.contrib.auth.views import LoginView, LogoutView

from .forms import LoginForm


class UserLoginView(LoginView):
    """Log a user in and send them to ``next`` (checked by Django) or home."""

    authentication_form = LoginForm
    template_name = "accounts/login.html"
    redirect_authenticated_user = True


class UserLogoutView(LogoutView):
    """Log the user out. Django only accepts POST, so a GET cannot log anyone out."""
