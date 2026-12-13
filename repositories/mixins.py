from django.core.exceptions import PermissionDenied
from django.http import Http404

from .permissions import RepositoryPermission, get_repository_permission


class RepositoryPermissionMixin:
    """Guard Django views that load a Repository through get_object()."""

    required_permission = RepositoryPermission.READ

    def get_object(self, queryset=None):
        repository = super().get_object(queryset)
        permission = get_repository_permission(self.request.user, repository)
        if permission == RepositoryPermission.NONE:
            raise Http404
        if permission < self.required_permission:
            raise PermissionDenied
        return repository
