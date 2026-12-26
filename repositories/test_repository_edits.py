from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase
from django.urls import reverse

from accounts.models import UserRole

from .models import Repository, Visibility
from .registry_token import repository_access


class RepositoryEditIntegrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.owner = user_model.objects.create_user(username="repository-owner")
        cls.other_user = user_model.objects.create_user(username="other-user")
        cls.admin = user_model.objects.create_user(
            username="repository-admin",
            role=UserRole.ADMIN,
        )
        cls.superadmin = user_model.objects.create_user(
            username="repository-superadmin",
            role=UserRole.SUPER_ADMIN,
        )
        cls.public_repository = Repository.objects.create(
            owner=cls.owner,
            name="public-api",
            description="Original public description",
            visibility=Visibility.PUBLIC,
        )
        cls.private_repository = Repository.objects.create(
            owner=cls.owner,
            name="private-api",
            visibility=Visibility.PRIVATE,
        )
        cls.public_official = Repository.objects.create(
            name="official-api",
            is_official=True,
        )

    @staticmethod
    def personal_edit_url(repository):
        return reverse(
            "repositories:edit",
            args=[repository.owner.username, repository.name],
        )

    @staticmethod
    def personal_detail_url(repository):
        return reverse(
            "repositories:detail",
            args=[repository.owner.username, repository.name],
        )

    @staticmethod
    def official_edit_url(repository):
        return reverse("repositories:official_edit", args=[repository.name])

    @staticmethod
    def official_detail_url(repository):
        return reverse("repositories:official_detail", args=[repository.name])

    def test_manager_can_edit_personal_settings_and_is_redirected_with_success(self):
        self.client.force_login(self.owner)

        with self.assertLogs("repositories.views", level="INFO") as captured:
            response = self.client.post(
                self.personal_edit_url(self.public_repository),
                {
                    "description": "Updated description",
                    "visibility": Visibility.PRIVATE,
                    "name": "tampered-name",
                    "owner": self.other_user.pk,
                },
                follow=True,
            )

        self.assertRedirects(response, self.personal_detail_url(self.public_repository))
        self.assertContains(response, "Repository repository-owner/public-api settings updated.")
        self.public_repository.refresh_from_db()
        self.assertEqual(self.public_repository.description, "Updated description")
        self.assertEqual(self.public_repository.visibility, Visibility.PRIVATE)
        self.assertEqual(self.public_repository.name, "public-api")
        self.assertEqual(self.public_repository.owner, self.owner)
        self.assertEqual(len(captured.records), 1)
        log_message = captured.records[0].getMessage()
        self.assertIn(f"repository_id={self.public_repository.pk}", log_message)
        self.assertIn(f"actor_id={self.owner.pk}", log_message)
        self.assertIn("changed_fields=description,visibility", log_message)
        self.assertIn("visibility_from=PUBLIC", log_message)
        self.assertIn("visibility_to=PRIVATE", log_message)
        self.assertNotIn("Updated description", log_message)

    def test_manager_can_edit_official_repository_and_return_to_unprefixed_details(self):
        self.client.force_login(self.admin)

        response = self.client.post(
            self.official_edit_url(self.public_official),
            {
                "description": "Updated official description",
                "visibility": Visibility.PRIVATE,
                "name": "changed-name",
                "owner": self.owner.pk,
            },
        )

        self.assertRedirects(
            response,
            self.official_detail_url(self.public_official),
            fetch_redirect_response=False,
        )
        self.public_official.refresh_from_db()
        self.assertEqual(self.public_official.description, "Updated official description")
        self.assertEqual(self.public_official.visibility, Visibility.PRIVATE)
        self.assertEqual(self.public_official.name, "official-api")
        self.assertIsNone(self.public_official.owner)

    def test_edit_page_exposes_no_immutable_fields_and_ignores_tampered_values(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.personal_edit_url(self.public_repository))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'name="name"')
        self.assertNotContains(response, 'name="owner"')
        self.assertContains(response, "Name and owner cannot be changed.")

        self.client.post(
            self.personal_edit_url(self.public_repository),
            {
                "description": self.public_repository.description,
                "visibility": Visibility.PUBLIC,
                "name": "renamed",
                "owner": self.other_user.pk,
            },
        )
        self.public_repository.refresh_from_db()
        self.assertEqual(self.public_repository.name, "public-api")
        self.assertEqual(self.public_repository.owner, self.owner)

    def test_non_managers_cannot_open_or_submit_edit_form(self):
        public_url = self.personal_edit_url(self.public_repository)
        self.assertRedirects(
            self.client.get(public_url),
            f"{reverse('accounts:login')}?next={public_url}",
            fetch_redirect_response=False,
        )

        self.client.force_login(self.other_user)
        self.assertEqual(self.client.get(public_url).status_code, 403)
        self.assertEqual(
            self.client.post(
                public_url,
                {"description": "Unauthorized", "visibility": Visibility.PRIVATE},
            ).status_code,
            403,
        )

        private_url = self.personal_edit_url(self.private_repository)
        self.assertEqual(self.client.get(private_url).status_code, 404)
        self.assertEqual(
            self.client.post(
                private_url,
                {"description": "Unauthorized", "visibility": Visibility.PUBLIC},
            ).status_code,
            404,
        )

        official_url = self.official_edit_url(self.public_official)
        self.assertEqual(self.client.get(official_url).status_code, 403)
        self.assertEqual(
            self.client.post(
                official_url,
                {"description": "Unauthorized", "visibility": Visibility.PRIVATE},
            ).status_code,
            403,
        )

    def test_visibility_change_immediately_affects_explore_and_registry_permissions(self):
        self.client.force_login(self.owner)
        self.assertTrue(
            repository_access(
                AnonymousUser(),
                ["repository:repository-owner/public-api:pull"],
            )
        )

        self.client.post(
            self.personal_edit_url(self.public_repository),
            {
                "description": self.public_repository.description,
                "visibility": Visibility.PRIVATE,
            },
        )

        explore_response = self.client_class().get(reverse("explore:list"))
        self.assertNotContains(explore_response, "repository-owner/public-api")
        self.assertEqual(
            repository_access(
                AnonymousUser(),
                ["repository:repository-owner/public-api:pull"],
            ),
            [],
        )
