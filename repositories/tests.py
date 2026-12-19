from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from accounts.models import UserRole

from .models import Repository, Star, Visibility
from .permissions import RepositoryPermission, get_repository_permission


class RepositoryModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="ana")
        cls.other_owner = get_user_model().objects.create_user(username="marko")

    def test_defaults_and_full_name(self):
        repository = Repository.objects.create(owner=self.owner, name="my-api")

        self.assertEqual(repository.visibility, Visibility.PUBLIC)
        self.assertFalse(repository.is_official)
        self.assertEqual(repository.full_name, "ana/my-api")
        self.assertIsNotNone(repository.created_at)
        self.assertIsNotNone(repository.updated_at)

    def test_accepts_registry_name_components(self):
        Repository(owner=self.owner, name="api.v2_test__worker--1").full_clean()

    def test_rejects_invalid_registry_name_components(self):
        for name in ("-api", "api.", "a..b", "a___b", "a-_b", "A", "a/b", "a b", "?"):
            with self.subTest(name=name):
                with self.assertRaises(ValidationError) as error:
                    Repository(owner=self.owner, name=name).full_clean()
                self.assertIn("name", error.exception.message_dict)

    def test_registry_path_length_and_namespace(self):
        Repository(owner=self.owner, name="x" * 251).full_clean()
        with self.assertRaises(ValidationError) as error:
            Repository(owner=self.owner, name="x" * 252).full_clean()
        self.assertIn("name", error.exception.message_dict)

        incompatible_owner = get_user_model().objects.create_user(username="-ana")
        with self.assertRaisesMessage(ValidationError, "cannot be used as a registry namespace"):
            Repository(owner=incompatible_owner, name="api").full_clean()

    def test_personal_names_are_unique_within_each_owner(self):
        Repository.objects.create(owner=self.owner, name="api")
        Repository.objects.create(owner=self.other_owner, name="api")

        with self.assertRaises(IntegrityError), transaction.atomic():
            Repository.objects.create(owner=self.owner, name="api")

    def test_official_repositories_use_unique_unprefixed_names(self):
        official = Repository.objects.create(is_official=True, name="api")
        Repository.objects.create(owner=self.owner, name="api")
        self.assertEqual(official.full_name, "api")

        with self.assertRaises(IntegrityError), transaction.atomic():
            Repository.objects.create(is_official=True, name="api")

    def test_a_user_can_star_a_repository_only_once(self):
        repository = Repository.objects.create(owner=self.owner, name="api")
        Star.objects.create(user=self.other_owner, repository=repository)

        with self.assertRaises(IntegrityError), transaction.atomic():
            Star.objects.create(user=self.other_owner, repository=repository)

    def test_database_enforces_owner_consistency_and_name_format(self):
        for attributes in (
            {"name": "api"},
            {"name": "api", "owner": self.owner, "is_official": True},
            {"name": "api..v2", "owner": self.owner},
        ):
            with self.subTest(attributes=attributes):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    Repository.objects.create(**attributes)


class RepositoryCreationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="ana")
        cls.other_owner = get_user_model().objects.create_user(username="marko")
        cls.url = reverse("repositories:create")

    def test_anonymous_requests_redirect_to_login(self):
        login = f"{reverse('accounts:login')}?next={self.url}"
        self.assertRedirects(self.client.get(self.url), login)
        self.assertRedirects(self.client.post(self.url), login)

    def test_administrators_cannot_create_personal_repositories(self):
        for role in (UserRole.ADMIN, UserRole.SUPER_ADMIN):
            with self.subTest(role=role):
                admin = get_user_model().objects.create_user(username=role.lower().replace("_", "-"), role=role)
                self.client.force_login(admin)
                self.assertEqual(self.client.get(self.url).status_code, 403)
                self.assertEqual(self.client.post(self.url, {"name": "api", "visibility": "PUBLIC"}).status_code, 403)
        self.assertFalse(Repository.objects.exists())

    def test_form_defaults_to_public(self):
        self.client.force_login(self.owner)
        response = self.client.get(self.url)
        self.assertEqual(response.context["form"]["visibility"].value(), Visibility.PUBLIC)

    def test_regular_user_creates_personal_repository(self):
        self.client.force_login(self.owner)
        response = self.client.post(
            self.url,
            {
                "name": "private-api",
                "description": "Example",
                "visibility": Visibility.PRIVATE,
                "owner": self.other_owner.pk,
                "is_official": "on",
            },
            follow=True,
        )

        self.assertRedirects(response, self.url)
        self.assertContains(response, "Repository ana/private-api created.")
        repository = Repository.objects.get()
        self.assertEqual(repository.owner, self.owner)
        self.assertEqual(repository.description, "Example")
        self.assertEqual(repository.visibility, Visibility.PRIVATE)
        self.assertFalse(repository.is_official)

    def test_invalid_input_and_duplicate_name_are_reported(self):
        self.client.force_login(self.owner)
        Repository.objects.create(name="taken", owner=self.owner)

        for name in ("Invalid", " api ", "taken"):
            with self.subTest(name=name):
                response = self.client.post(self.url, {"name": name, "visibility": "PUBLIC"})
                self.assertEqual(response.status_code, 200)
                self.assertIn("name", response.context["form"].errors)

        response = self.client.post(self.url, {"name": "api", "visibility": "invalid"})
        self.assertIn("visibility", response.context["form"].errors)
        self.assertEqual(Repository.objects.count(), 1)


class OfficialRepositoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.regular_user = user_model.objects.create_user(username="regular-user")
        cls.admin = user_model.objects.create_user(username="admin-user", role=UserRole.ADMIN)
        cls.superadmin = user_model.objects.create_superuser(
            username="root-admin", role=UserRole.SUPER_ADMIN
        )
        cls.list_url = reverse("official_repositories:list")
        cls.create_url = reverse("official_repositories:create")

    def test_anonymous_and_regular_users_cannot_access_official_workflow(self):
        login = f"{reverse('accounts:login')}?next={self.list_url}"
        self.assertRedirects(self.client.get(self.list_url), login)
        self.assertRedirects(
            self.client.get(self.create_url),
            f"{reverse('accounts:login')}?next={self.create_url}",
        )

        self.client.force_login(self.regular_user)
        self.assertEqual(self.client.get(self.list_url).status_code, 403)
        self.assertEqual(self.client.get(self.create_url).status_code, 403)
        self.assertEqual(
            self.client.post(
                self.create_url,
                {"name": "unapproved", "description": "No", "visibility": "PUBLIC"},
            ).status_code,
            403,
        )
        self.assertFalse(Repository.objects.exists())

    def test_official_form_does_not_expose_owner_or_official_status(self):
        self.client.force_login(self.admin)

        response = self.client.get(self.create_url)

        self.assertNotIn("owner", response.context["form"].fields)
        self.assertNotIn("is_official", response.context["form"].fields)

    def test_each_administrator_role_can_create_public_or_private_official_repositories(self):
        cases = (
            (self.admin, "admin-image", Visibility.PUBLIC),
            (self.superadmin, "system-image", Visibility.PRIVATE),
        )
        for administrator, name, visibility in cases:
            with self.subTest(role=administrator.role, visibility=visibility):
                self.client.force_login(administrator)
                response = self.client.post(
                    self.create_url,
                    {
                        "name": name,
                        "description": "Official image",
                        "visibility": visibility,
                        "owner": self.regular_user.pk,
                        "is_official": "",
                    },
                    follow=True,
                )

                self.assertRedirects(response, self.list_url)
                self.assertContains(response, f"Official repository {name} created.")
                repository = Repository.objects.get(name=name)
                self.assertIsNone(repository.owner)
                self.assertTrue(repository.is_official)
                self.assertEqual(repository.description, "Official image")
                self.assertEqual(repository.visibility, visibility)
                self.assertEqual(
                    get_repository_permission(administrator, repository),
                    RepositoryPermission.ADMIN,
                )

    def test_duplicate_official_name_is_reported_without_creating_another(self):
        Repository.objects.create(name="busybox", is_official=True)
        self.client.force_login(self.admin)

        response = self.client.post(
            self.create_url,
            {"name": "busybox", "description": "", "visibility": Visibility.PUBLIC},
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("name", response.context["form"].errors)
        self.assertEqual(
            Repository.objects.filter(is_official=True, name="busybox").count(),
            1,
        )

    def test_official_list_shows_unprefixed_name_and_docker_official_image_badge(self):
        Repository.objects.create(name="busybox", is_official=True)
        Repository.objects.create(name="busybox", owner=self.regular_user)
        self.client.force_login(self.admin)

        response = self.client.get(self.list_url)

        self.assertContains(response, "busybox")
        self.assertContains(
            response,
            f'href="{reverse("repositories:official_detail", args=["busybox"])}"',
        )
        self.assertContains(response, "Docker Official Image")
        self.assertEqual(
            list(response.context["official_repositories"]),
            [Repository.objects.get(is_official=True)],
        )


class RepositoryStarTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.user = user_model.objects.create_user(username="stargazer")
        cls.other_user = user_model.objects.create_user(username="repository-owner")
        cls.admin = user_model.objects.create_user(
            username="star-admin", role=UserRole.ADMIN
        )
        cls.superadmin = user_model.objects.create_user(
            username="star-superadmin", role=UserRole.SUPER_ADMIN
        )
        cls.public_repository = Repository.objects.create(
            owner=cls.other_user,
            name="public-api",
        )
        cls.own_repository = Repository.objects.create(
            owner=cls.user,
            name="own-api",
        )
        cls.private_repository = Repository.objects.create(
            owner=cls.other_user,
            name="private-api",
            visibility=Visibility.PRIVATE,
        )
        cls.official_repository = Repository.objects.create(
            is_official=True,
            name="official-api",
        )
        cls.explore_url = reverse("explore:list")

    def test_regular_user_can_star_and_unstar_public_repositories(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("repositories:star", args=[self.public_repository.pk])
        )
        self.assertRedirects(response, self.explore_url)
        self.assertTrue(
            Star.objects.filter(
                user=self.user,
                repository=self.public_repository,
            ).exists()
        )

        response = self.client.post(
            reverse("repositories:star", args=[self.public_repository.pk])
        )
        self.assertRedirects(response, self.explore_url)
        self.assertEqual(
            Star.objects.filter(
                user=self.user,
                repository=self.public_repository,
            ).count(),
            1,
        )

        response = self.client.post(
            reverse("repositories:unstar", args=[self.public_repository.pk])
        )
        self.assertRedirects(response, self.explore_url)
        self.assertFalse(
            Star.objects.filter(
                user=self.user,
                repository=self.public_repository,
            ).exists()
        )

        response = self.client.post(
            reverse("repositories:unstar", args=[self.public_repository.pk])
        )
        self.assertRedirects(response, self.explore_url)

    def test_regular_user_can_star_public_official_repository(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("repositories:star", args=[self.official_repository.pk])
        )

        self.assertRedirects(response, self.explore_url)
        self.assertTrue(
            Star.objects.filter(
                user=self.user,
                repository=self.official_repository,
            ).exists()
        )

    def test_anonymous_users_cannot_post_star_actions(self):
        for action in ("star", "unstar"):
            with self.subTest(action=action):
                url = reverse(
                    f"repositories:{action}",
                    args=[self.public_repository.pk],
                )
                login_url = f"{reverse('accounts:login')}?next={url}"
                self.assertRedirects(self.client.post(url), login_url)

    def test_administrators_cannot_post_star_actions(self):
        for administrator in (self.admin, self.superadmin):
            self.client.force_login(administrator)
            for action in ("star", "unstar"):
                with self.subTest(role=administrator.role, action=action):
                    response = self.client.post(
                        reverse(
                            f"repositories:{action}",
                            args=[self.public_repository.pk],
                        )
                    )
                    self.assertEqual(response.status_code, 403)
            self.client.logout()

        self.assertFalse(Star.objects.exists())

    def test_users_cannot_post_star_actions_for_their_own_repository(self):
        self.client.force_login(self.user)

        for action in ("star", "unstar"):
            with self.subTest(action=action):
                response = self.client.post(
                    reverse(
                        f"repositories:{action}",
                        args=[self.own_repository.pk],
                    )
                )
                self.assertEqual(response.status_code, 403)

        self.assertFalse(Star.objects.exists())

    def test_users_cannot_post_star_actions_for_private_repositories(self):
        self.client.force_login(self.user)

        for action in ("star", "unstar"):
            with self.subTest(action=action):
                response = self.client.post(
                    reverse(
                        f"repositories:{action}",
                        args=[self.private_repository.pk],
                    )
                )
                self.assertEqual(response.status_code, 404)

        self.assertFalse(Star.objects.exists())

    def test_star_actions_accept_only_post(self):
        self.client.force_login(self.user)

        for action in ("star", "unstar"):
            with self.subTest(action=action):
                response = self.client.get(
                    reverse(
                        f"repositories:{action}",
                        args=[self.public_repository.pk],
                    )
                )
                self.assertEqual(response.status_code, 405)

    def test_explore_shows_public_repositories_and_star_control_to_regular_users(self):
        self.client.force_login(self.user)

        response = self.client.get(self.explore_url)

        self.assertContains(response, self.public_repository.full_name)
        self.assertContains(response, self.official_repository.full_name)
        self.assertContains(
            response,
            f'href="{reverse("repositories:detail", args=[self.other_user.username, self.public_repository.name])}"',
        )
        self.assertContains(
            response,
            f'href="{reverse("repositories:official_detail", args=[self.official_repository.name])}"',
        )
        self.assertNotContains(response, self.private_repository.full_name)
        self.assertContains(response, "Star")
        self.assertNotContains(response, "Unstar")
        self.assertEqual(response.content.count(b"repository-star-button"), 2)
        self.assertEqual(response.context["repositories"].count(), 3)

    def test_explore_displays_unstar_for_a_repository_already_starred(self):
        Star.objects.create(user=self.user, repository=self.public_repository)
        self.client.force_login(self.user)

        response = self.client.get(self.explore_url)

        self.assertContains(response, "Unstar")
        self.assertContains(response, "repository-star-button is-starred")
        self.assertContains(response, 'aria-pressed="true"')

    def test_anonymous_users_and_administrators_do_not_see_star_controls(self):
        anonymous_response = self.client.get(self.explore_url)
        self.assertContains(anonymous_response, self.public_repository.full_name)
        self.assertNotContains(anonymous_response, "repository-star-button")

        for administrator in (self.admin, self.superadmin):
            with self.subTest(role=administrator.role):
                self.client.force_login(administrator)
                response = self.client.get(self.explore_url)
                self.assertNotContains(response, "repository-star-button")
