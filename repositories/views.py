from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.db import IntegrityError, transaction
from django.urls import reverse_lazy
from django.views.generic import CreateView

from .forms import DUPLICATE_NAME_MESSAGE, RepositoryForm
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
