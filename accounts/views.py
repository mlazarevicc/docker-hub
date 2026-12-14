import logging

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import LoginView, LogoutView, PasswordChangeView
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.views import View
from django.views.generic import CreateView, FormView, ListView, UpdateView

from .forms import (
    AdministratorCreationForm,
    BadgeAssignmentForm,
    EMAIL_ALREADY_EXISTS_ERROR,
    LoginForm,
    PasswordChangeForm,
    RegistrationForm,
    UserProfileForm,
)
from .models import PublisherBadge, User, UserRole


logger = logging.getLogger(__name__)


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


class AdministratorManagementView(LoginRequiredMixin, FormView):
    form_class = AdministratorCreationForm
    template_name = "accounts/administrator_management.html"
    success_url = reverse_lazy("accounts:administrator_management")

    def dispatch(self, request, *args, **kwargs):
        if (
            request.user.is_authenticated
            and not request.user.is_superadmin_role
        ):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["administrators"] = User.objects.filter(
            role=UserRole.ADMIN
        ).order_by("username")
        return context

    def form_valid(self, form):
        administrator = form.save()
        logger.info("Administrator account created (user_id=%s)", administrator.pk)
        messages.success(
            self.request,
            f"Administrator account for {administrator.username} has been created.",
        )
        return super().form_valid(form)


class RegularUserListView(LoginRequiredMixin, ListView):
    template_name = "accounts/user_list.html"
    context_object_name = "regular_users"
    paginate_by = 25

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not request.user.is_admin_role:
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        queryset = User.objects.filter(role=UserRole.USER)
        search_query = self.request.GET.get("q", "").strip()
        if search_query:
            queryset = queryset.filter(
                Q(username__icontains=search_query)
                | Q(email__icontains=search_query)
            )
        return queryset.order_by("username", "pk")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["search_query"] = self.request.GET.get("q", "").strip()
        context["badge_choices"] = (("", "None"), *PublisherBadge.choices)
        return context


class UserBadgeUpdateView(LoginRequiredMixin, View):
    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not request.user.is_admin_role:
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def post(self, request, pk):
        target = get_object_or_404(User, pk=pk, role=UserRole.USER)
        form = BadgeAssignmentForm(request.POST)
        if form.is_valid():
            old_badge = target.badge
            new_badge = form.cleaned_data["badge"] or None
            if old_badge != new_badge:
                target.badge = new_badge
                target.save(update_fields=["badge"])
                logger.info(
                    "User badge changed (actor_id=%s target_user_id=%s "
                    "old_badge=%s new_badge=%s)",
                    request.user.pk,
                    target.pk,
                    old_badge or "None",
                    new_badge or "None",
                )
                messages.success(request, f"Badge for {target.username} updated.")
            else:
                messages.info(request, f"{target.username} already has that badge.")
        else:
            messages.error(request, "Select a valid badge.")

        query_string = request.GET.urlencode()
        success_url = reverse("accounts:user_directory")
        if query_string:
            success_url = f"{success_url}?{query_string}"
        return redirect(success_url)


class RequiredPasswordChangeView(PasswordChangeView):
    form_class = PasswordChangeForm
    template_name = "accounts/password_change.html"
    success_url = reverse_lazy("home")
