from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.views import View
from django.views.generic import CreateView, ListView

from accounts.models import UserRole

from .forms import (
    DUPLICATE_NAME_MESSAGE,
    OFFICIAL_DUPLICATE_NAME_MESSAGE,
    OfficialRepositoryForm,
    RepositoryForm,
)
from .models import Repository, Star, Visibility
from .permissions import can_star_repository


class RepositoryCreateView(LoginRequiredMixin, UserPassesTestMixin, CreateView):
    form_class = RepositoryForm
    template_name = "repositories/create.html"
    success_url = reverse_lazy("repositories:create")

    def test_func(self):
        return not self.request.user.is_admin_role

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "owner": self.request.user}

    def form_valid(self, form):
        try:
            with transaction.atomic():
                response = super().form_valid(form)
        except IntegrityError:
            if not Repository.objects.filter(
                owner=self.request.user, name=form.instance.name
            ).exists():
                raise
            form.add_error("name", DUPLICATE_NAME_MESSAGE)
            return self.form_invalid(form)

        messages.success(self.request, f"Repository {self.object.full_name} created.")
        return response


class OfficialRepositoryListView(LoginRequiredMixin, UserPassesTestMixin, ListView):
    model = Repository
    context_object_name = "official_repositories"
    template_name = "repositories/official_list.html"

    def test_func(self):
        return self.request.user.is_admin_role

    def get_queryset(self):
        return Repository.objects.filter(is_official=True).order_by("name")


class OfficialRepositoryCreateView(LoginRequiredMixin, UserPassesTestMixin, CreateView):
    form_class = OfficialRepositoryForm
    template_name = "repositories/create.html"
    success_url = reverse_lazy("official_repositories:list")

    def test_func(self):
        return self.request.user.is_admin_role

    def form_valid(self, form):
        form.instance.owner = None
        form.instance.is_official = True
        try:
            with transaction.atomic():
                response = super().form_valid(form)
        except IntegrityError:
            if not Repository.objects.filter(
                is_official=True, name=form.instance.name
            ).exists():
                raise
            form.add_error("name", OFFICIAL_DUPLICATE_NAME_MESSAGE)
            return self.form_invalid(form)

        messages.success(
            self.request,
            f"Official repository {self.object.full_name} created.",
        )
        return response


class RepositoryStarActionView(LoginRequiredMixin, UserPassesTestMixin, View):
    http_method_names = ["post"]

    def test_func(self):
        return (
            self.request.user.role == UserRole.USER
            and not self.request.user.must_change_password
        )

    def post(self, request, pk):
        repository = get_object_or_404(
            Repository,
            pk=pk,
            visibility=Visibility.PUBLIC,
        )
        if not can_star_repository(request.user, repository):
            raise PermissionDenied

        self.update_star(request.user, repository)
        return redirect(reverse("explore:list"))


class StarRepositoryView(RepositoryStarActionView):
    def update_star(self, user, repository):
        Star.objects.get_or_create(user=user, repository=repository)


class UnstarRepositoryView(RepositoryStarActionView):
    def update_star(self, user, repository):
        Star.objects.filter(user=user, repository=repository).delete()
