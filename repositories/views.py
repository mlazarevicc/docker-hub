import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.views import View
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from accounts.models import UserRole

from .forms import (
    DUPLICATE_NAME_MESSAGE,
    OFFICIAL_DUPLICATE_NAME_MESSAGE,
    OfficialRepositoryForm,
    RepositoryForm,
    RepositorySettingsForm,
)
from .mixins import RepositoryPermissionMixin
from .models import Repository, Star, Visibility
from .permissions import (
    RepositoryPermission,
    can_star_repository,
    get_repository_permission,
)
from .registry import RegistryError, get_registry_service

logger = logging.getLogger(__name__)


def repository_detail_url(repository):
    if repository.is_official:
        return reverse("repositories:official_detail", args=[repository.name])
    return reverse(
        "repositories:detail",
        args=[repository.owner.username, repository.name],
    )


class RepositoryListView(LoginRequiredMixin, ListView):
    context_object_name = "repositories"
    template_name = "repositories/list.html"
    paginate_by = 25

    def get_queryset(self):
        repositories = Repository.objects.filter(
            owner=self.request.user,
            is_official=False,
        )
        search_query = self.request.GET.get("q", "").strip()
        if search_query:
            repositories = repositories.filter(name__icontains=search_query)

        visibility = self.request.GET.get("visibility", "")
        if visibility in Visibility.values:
            repositories = repositories.filter(visibility=visibility)

        return repositories.order_by("-updated_at", "name", "pk")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["search_query"] = self.request.GET.get("q", "").strip()
        visibility = self.request.GET.get("visibility", "")
        context["visibility_filter"] = (
            visibility if visibility in Visibility.values else ""
        )
        context["visibility_choices"] = Visibility.choices
        return context


class RepositoryDetailView(RepositoryPermissionMixin, DetailView):
    context_object_name = "repository"
    template_name = "repositories/detail.html"
    slug_field = "name"
    slug_url_kwarg = "name"

    def get_queryset(self):
        repositories = Repository.objects.select_related("owner")
        if "owner" in self.kwargs:
            return repositories.filter(
                is_official=False,
                owner__username=self.kwargs["owner"],
                name=self.kwargs["name"],
            )
        return repositories.filter(is_official=True, name=self.kwargs["name"])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["can_manage"] = (
            get_repository_permission(self.request.user, self.object)
            >= RepositoryPermission.ADMIN
        )
        context["registry_origin"] = settings.REGISTRY_TOKEN_ORIGIN.rstrip("/")
        context["registry_error"] = False
        try:
            context["tags"] = get_registry_service().list_tags(self.object)
        except RegistryError:
            context["tags"] = []
            context["registry_error"] = True
        return context


class RepositoryEditView(LoginRequiredMixin, RepositoryPermissionMixin, UpdateView):
    context_object_name = "repository"
    form_class = RepositorySettingsForm
    template_name = "repositories/edit.html"
    required_permission = RepositoryPermission.ADMIN
    slug_field = "name"
    slug_url_kwarg = "name"

    def get_queryset(self):
        repositories = Repository.objects.select_related("owner")
        if "owner" in self.kwargs:
            return repositories.filter(
                is_official=False,
                owner__username=self.kwargs["owner"],
                name=self.kwargs["name"],
            )
        return repositories.filter(is_official=True, name=self.kwargs["name"])

    def get_success_url(self):
        return repository_detail_url(self.object)

    def form_valid(self, form):
        changed_fields = tuple(form.changed_data)
        previous_visibility = form.initial["visibility"]
        response = super().form_valid(form)
        messages.success(
            self.request,
            f"Repository {self.object.full_name} settings updated.",
        )
        if changed_fields:
            logger.info(
                "Repository settings updated repository_id=%s repository=%s "
                "actor_id=%s changed_fields=%s visibility_from=%s visibility_to=%s",
                self.object.pk,
                self.object.full_name,
                self.request.user.pk,
                ",".join(changed_fields),
                previous_visibility,
                self.object.visibility,
            )
        return response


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
