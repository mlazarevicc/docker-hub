from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.db import IntegrityError, transaction
from django.urls import reverse_lazy
from django.views.generic import CreateView, ListView

from .forms import (
    DUPLICATE_NAME_MESSAGE,
    OFFICIAL_DUPLICATE_NAME_MESSAGE,
    OfficialRepositoryForm,
    RepositoryForm,
)
from .models import Repository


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
