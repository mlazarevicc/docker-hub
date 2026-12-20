from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import UserRole

from .models import Repository, Visibility


class MyRepositoriesIntegrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.user = user_model.objects.create_user(username="repository-owner")
        cls.other_user = user_model.objects.create_user(username="other-owner")
        cls.admin = user_model.objects.create_user(
            username="repository-admin",
            role=UserRole.ADMIN,
        )
        cls.superadmin = user_model.objects.create_user(
            username="repository-superadmin",
            role=UserRole.SUPER_ADMIN,
        )
        cls.public_repository = Repository.objects.create(
            owner=cls.user,
            name="public-api",
            description="Public API image",
            visibility=Visibility.PUBLIC,
        )
        cls.private_repository = Repository.objects.create(
            owner=cls.user,
            name="private-worker",
            description="Private worker image",
            visibility=Visibility.PRIVATE,
        )
        cls.other_repository = Repository.objects.create(
            owner=cls.other_user,
            name="other-api",
            description="Do not expose this repository",
        )
        cls.url = reverse("repositories:list")

    def test_anonymous_users_are_redirected_to_login(self):
        self.assertRedirects(
            self.client.get(self.url),
            f"{reverse('accounts:login')}?next={self.url}",
        )

    def test_list_shows_only_current_users_repositories_and_required_fields(self):
        self.client.force_login(self.user)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "repository-owner/public-api")
        self.assertContains(response, "repository-owner/private-worker")
        self.assertContains(response, "Public API image")
        self.assertContains(response, "Private worker image")
        self.assertContains(response, "Public")
        self.assertContains(response, "Private")
        self.assertContains(
            response,
            self.public_repository.updated_at.strftime("%Y"),
        )
        self.assertContains(
            response,
            f'href="{reverse("repositories:detail", args=["repository-owner", "public-api"])}"',
        )
        self.assertNotContains(response, "other-api")
        self.assertNotContains(response, "Do not expose this repository")

    def test_name_and_visibility_filters_can_be_combined(self):
        self.client.force_login(self.user)

        response = self.client.get(
            self.url,
            {"q": "WORK", "visibility": Visibility.PRIVATE},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            list(response.context["repositories"]),
            [self.private_repository],
        )
        self.assertContains(response, "repository-owner/private-worker")
        self.assertNotContains(response, "repository-owner/public-api")
        self.assertNotContains(response, "other-api")
        self.assertEqual(response.context["search_query"], "WORK")
        self.assertEqual(
            response.context["visibility_filter"],
            Visibility.PRIVATE,
        )

    def test_invalid_visibility_filter_is_ignored(self):
        self.client.force_login(self.user)

        response = self.client.get(self.url, {"visibility": "UNKNOWN"})

        self.assertEqual(
            set(response.context["repositories"]),
            {self.public_repository, self.private_repository},
        )
        self.assertEqual(response.context["visibility_filter"], "")

    def test_empty_state_links_to_create_and_admins_do_not_get_dead_end_link(self):
        self.client.force_login(self.other_user)
        self.other_repository.delete()

        response = self.client.get(self.url)

        self.assertContains(response, "You have not created any repositories yet.")
        self.assertContains(response, "Create a repository")
        self.assertContains(
            response,
            f'href="{reverse("repositories:create")}"',
        )

        self.client.force_login(self.admin)
        admin_response = self.client.get(self.url)
        self.assertEqual(admin_response.status_code, 200)
        self.assertContains(admin_response, "You have not created any repositories yet.")
        self.assertNotContains(admin_response, "Create a repository")

    def test_all_authenticated_roles_see_only_repositories_they_own(self):
        admin_repository = Repository.objects.create(
            owner=self.admin,
            name="admin-owned",
        )
        superadmin_repository = Repository.objects.create(
            owner=self.superadmin,
            name="root-owned",
        )

        for account, own_repository in (
            (self.user, self.public_repository),
            (self.admin, admin_repository),
            (self.superadmin, superadmin_repository),
        ):
            with self.subTest(role=account.role):
                self.client.force_login(account)
                response = self.client.get(self.url)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, own_repository.full_name)
                self.assertNotContains(response, self.other_repository.full_name)
                self.assertNotContains(
                    response,
                    admin_repository.full_name
                    if account != self.admin
                    else superadmin_repository.full_name,
                )

    def test_pagination_preserves_active_filters(self):
        paged_repositories = [
            Repository.objects.create(
                owner=self.user,
                name=f"paged-image-{index:02}",
                visibility=Visibility.PUBLIC,
            )
            for index in range(27)
        ]
        self.client.force_login(self.user)

        first_page = self.client.get(
            self.url,
            {"q": "paged-image", "visibility": Visibility.PUBLIC},
        )

        self.assertTrue(first_page.context["is_paginated"])
        self.assertEqual(first_page.context["page_obj"].number, 1)
        self.assertEqual(first_page.context["paginator"].count, 27)
        self.assertContains(
            first_page,
            "q=paged-image&amp;visibility=PUBLIC&amp;page=2",
        )

        second_page = self.client.get(
            self.url,
            {"q": "paged-image", "visibility": Visibility.PUBLIC, "page": 2},
        )

        self.assertEqual(second_page.context["page_obj"].number, 2)
        self.assertEqual(len(second_page.context["repositories"]), 2)
        self.assertEqual(
            set(second_page.context["repositories"]),
            set(paged_repositories[:2]),
        )
