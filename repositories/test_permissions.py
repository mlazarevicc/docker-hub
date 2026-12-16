from itertools import product
from unittest.mock import Mock

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.test import RequestFactory, SimpleTestCase
from django.views.generic import DetailView

from accounts.models import User, UserRole

from .mixins import RepositoryPermissionMixin
from .models import Repository, Visibility
from .permissions import (
    RepositoryPermission,
    can_star_repository,
    get_repository_permission,
)


class RepositoryPermissionTests(SimpleTestCase):
    def test_role_and_visibility_matrix(self):
        users = (
            AnonymousUser(),
            User(pk=2, role=UserRole.USER),
            User(pk=3, role=UserRole.ADMIN),
            User(pk=4, role=UserRole.SUPER_ADMIN),
        )
        cases = (
            (False, Visibility.PUBLIC, ("READ", "READ", "READ", "READ")),
            (False, Visibility.PRIVATE, ("NONE", "NONE", "NONE", "NONE")),
            (True, Visibility.PUBLIC, ("READ", "READ", "ADMIN", "ADMIN")),
            (True, Visibility.PRIVATE, ("NONE", "NONE", "ADMIN", "ADMIN")),
        )
        for is_official, visibility, expected_permissions in cases:
            repository = Repository(
                name="api", owner_id=None if is_official else 1,
                is_official=is_official, visibility=visibility,
            )
            for user, expected in zip(users, expected_permissions):
                with self.subTest(official=is_official, visibility=visibility, user=user.pk):
                    self.assertIs(
                        get_repository_permission(user, repository),
                        RepositoryPermission[expected],
                    )

    def test_only_regular_users_can_star_public_repositories_they_do_not_own(self):
        regular_user = User(pk=2, role=UserRole.USER)
        other_user_repository = Repository(
            name="api",
            owner_id=1,
            visibility=Visibility.PUBLIC,
        )
        cases = (
            (regular_user, other_user_repository, True),
            (
                regular_user,
                Repository(
                    name="api",
                    owner_id=regular_user.pk,
                    visibility=Visibility.PUBLIC,
                ),
                False,
            ),
            (
                regular_user,
                Repository(
                    name="api",
                    owner_id=1,
                    visibility=Visibility.PRIVATE,
                ),
                False,
            ),
            (AnonymousUser(), other_user_repository, False),
            (User(pk=3, role=UserRole.ADMIN), other_user_repository, False),
            (User(pk=4, role=UserRole.SUPER_ADMIN), other_user_repository, False),
            (
                    User(pk=5, role=UserRole.USER, must_change_password=True),
                    other_user_repository,
                    False,
            ),
        )
        for user, repository, expected in cases:
            with self.subTest(user=user, repository=repository):
                self.assertEqual(can_star_repository(user, repository), expected)

    def test_personal_owner_can_manage_regardless_of_visibility(self):
        for role, visibility in product(UserRole, Visibility):
            with self.subTest(role=role, visibility=visibility):
                user = User(pk=1, role=role)
                repository = Repository(name="api", owner_id=user.pk, visibility=visibility)
                self.assertIs(get_repository_permission(user, repository), RepositoryPermission.ADMIN)

    def test_pending_password_change_grants_no_permission(self):
        for role, visibility, is_official in product(UserRole, Visibility, (False, True)):
            with self.subTest(role=role, visibility=visibility, official=is_official):
                user = User(pk=1, role=role, must_change_password=True)
                repository = Repository(
                    name="api", owner_id=None if is_official else user.pk,
                    is_official=is_official, visibility=visibility,
                )
                self.assertIs(get_repository_permission(user, repository), RepositoryPermission.NONE)


class RepositoryPermissionMixinTests(SimpleTestCase):
    def request_repository(self, user, repository, required_permission=RepositoryPermission.READ):
        class RepositoryView(RepositoryPermissionMixin, DetailView):
            def render_to_response(self, context, **response_kwargs):
                return HttpResponse(self.object.name)

        request = RequestFactory().get("/")
        request.user = user
        queryset = Mock()
        queryset.all.return_value = queryset
        queryset.filter.return_value = queryset
        queryset.get.return_value = repository
        view = RepositoryView.as_view(
            queryset=queryset, required_permission=required_permission, slug_field="name"
        )
        return view(request, slug=repository.name)

    def test_public_repository_can_be_viewed_anonymously(self):
        repository = Repository(name="api", owner_id=1, visibility=Visibility.PUBLIC)
        response = self.request_repository(AnonymousUser(), repository)
        self.assertEqual(response.status_code, 200)

    def test_hidden_repository_raises_404_even_for_management(self):
        repository = Repository(name="api", owner_id=1, visibility=Visibility.PRIVATE)
        user = User(pk=2)
        for required in (RepositoryPermission.READ, RepositoryPermission.ADMIN):
            with self.subTest(required=required):
                with self.assertRaises(Http404):
                    self.request_repository(user, repository, required)

    def test_visible_repository_raises_403_without_management_permission(self):
        repository = Repository(name="api", owner_id=1, visibility=Visibility.PUBLIC)
        with self.assertRaises(PermissionDenied):
            self.request_repository(User(pk=2), repository, RepositoryPermission.ADMIN)

    def test_owner_can_access_management_view(self):
        repository = Repository(name="api", owner_id=1, visibility=Visibility.PRIVATE)
        response = self.request_repository(User(pk=1), repository, RepositoryPermission.ADMIN)
        self.assertEqual(response.status_code, 200)
