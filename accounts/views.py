from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import LoginView, LogoutView, PasswordChangeView
from django.db import IntegrityError, transaction
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.views.generic import CreateView, UpdateView

from .forms import (
    EMAIL_ALREADY_EXISTS_ERROR,
    LoginForm,
    PasswordChangeForm,
    RegistrationForm,
    UserProfileForm,
)
from .models import User


class UserLoginView(LoginView):
    """Log a user in and send them to ``next`` (checked by Django) or home."""

    authentication_form = LoginForm
    template_name = "accounts/login.html"
    redirect_authenticated_user = True


class UserLogoutView(LogoutView):
    """Log the user out. Django only accepts POST, so a GET cannot log anyone out."""


class UserRegistrationView(CreateView):
    form_class = RegistrationForm
    template_name = "accounts/register.html"
    success_url = reverse_lazy("accounts:login")

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect("home")
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(
            self.request,
            "Your account has been created. You can now log in.",
        )
        return response


class UserProfileView(LoginRequiredMixin, UpdateView):
    form_class = UserProfileForm
    template_name = "accounts/profile.html"
    success_url = reverse_lazy("accounts:profile")

    def get_object(self, queryset=None):
        return self.request.user

    def form_valid(self, form):
        try:
            with transaction.atomic():
                return super().form_valid(form)
        except IntegrityError:
            email = form.cleaned_data["email"]
            if (
                User.objects.filter(email__iexact=email)
                .exclude(pk=self.request.user.pk)
                .exists()
            ):
                form.add_error(
                    "email",
                    EMAIL_ALREADY_EXISTS_ERROR,
                )
                return self.form_invalid(form)
            raise


class RequiredPasswordChangeView(PasswordChangeView):
    form_class = PasswordChangeForm
    template_name = "accounts/password_change.html"
    success_url = reverse_lazy("home")
