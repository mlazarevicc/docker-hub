from enum import IntEnum

from accounts.models import UserRole

from .models import Visibility


class RepositoryPermission(IntEnum):
    NONE = 0
    READ = 1
    ADMIN = 2


def get_repository_permission(user, repository):
    """Return the user's permission for an existing repository."""
    if user.is_authenticated:
        if user.must_change_password:
            return RepositoryPermission.NONE
        if repository.is_official:
            if user.is_admin_role:
                return RepositoryPermission.ADMIN
        elif repository.owner_id is not None and repository.owner_id == user.pk:
            return RepositoryPermission.ADMIN

    if repository.visibility == Visibility.PUBLIC:
        return RepositoryPermission.READ
    return RepositoryPermission.NONE


def can_star_repository(user, repository):
    return (
        user.is_authenticated
        and user.role == UserRole.USER
        and not user.must_change_password
        and repository.visibility == Visibility.PUBLIC
        and repository.owner_id != user.pk
    )
