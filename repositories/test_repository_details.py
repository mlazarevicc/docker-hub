from datetime import datetime, timezone
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import UserRole

from .models import Repository, Visibility
from .registry import RegistryError, TagMetadata


@override_settings(REGISTRY_TOKEN_ORIGIN="https://registry.example.test")
class RepositoryDetailIntegrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.owner = user_model.objects.create_user(username="repository-owner")
        cls.other_user = user_model.objects.create_user(username="other-user")
        cls.admin = user_model.objects.create_user(
            username="repository-admin", role=UserRole.ADMIN
        )
        cls.superadmin = user_model.objects.create_user(
            username="repository-superadmin", role=UserRole.SUPER_ADMIN
        )
        cls.public_repository = Repository.objects.create(
            owner=cls.owner,
            name="public-api",
            description="A public container image",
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
        cls.private_official = Repository.objects.create(
            name="private-official",
            is_official=True,
            visibility=Visibility.PRIVATE,
        )

    def setUp(self):
        self.registry = Mock()
        self.registry.list_tags.return_value = []
        self.registry_patch = patch(
            "repositories.views.get_registry_service",
            return_value=self.registry,
        )
        self.registry_patch.start()
        self.addCleanup(self.registry_patch.stop)

    @staticmethod
    def personal_url(repository):
        return reverse(
            "repositories:detail",
            args=[repository.owner.username, repository.name],
        )

    @staticmethod
    def official_url(repository):
        return reverse("repositories:official_detail", args=[repository.name])

    def test_anonymous_users_can_view_public_personal_and_unprefixed_official_pages(self):
        personal_response = self.client.get(self.personal_url(self.public_repository))
        official_response = self.client.get(self.official_url(self.public_official))

        self.assertEqual(personal_response.status_code, 200)
        self.assertContains(personal_response, "repository-owner/public-api")
        self.assertContains(personal_response, "A public container image")
        self.assertContains(personal_response, "Public")
        self.assertContains(personal_response, "repository-owner")
        self.assertEqual(official_response.status_code, 200)
        self.assertContains(official_response, "official-api")
        self.assertContains(official_response, "Docker Official Image")
        self.assertNotContains(official_response, "/official-api")
        self.assertNotContains(personal_response, "repository-actions")
        self.assertNotContains(official_response, "repository-actions")

    def test_tag_metadata_and_ready_to_copy_pull_command_are_rendered(self):
        self.registry.list_tags.return_value = [
            TagMetadata(
                name="v1",
                size=512,
                pushed_at=datetime(2026, 1, 2, 12, tzinfo=timezone.utc),
            )
        ]

        response = self.client.get(self.personal_url(self.public_repository))

        self.assertContains(response, "v1")
        self.assertContains(response, "512")
        self.assertContains(response, "bytes")
        self.assertContains(response, "Jan. 2, 2026")
        self.assertContains(
            response,
            "docker pull https://registry.example.test/repository-owner/public-api:v1",
        )

    def test_empty_repository_and_registry_failure_have_distinct_safe_states(self):
        empty_response = self.client.get(self.personal_url(self.public_repository))
        self.assertContains(empty_response, "This repository has no tags yet.")

        self.registry.list_tags.side_effect = RegistryError("upstream detail must not leak")
        error_response = self.client.get(self.personal_url(self.public_repository))

        self.assertContains(error_response, "Tag information is temporarily unavailable.")
        self.assertNotContains(error_response, "upstream detail must not leak")
        self.assertNotContains(error_response, "This repository has no tags yet.")

    def test_private_repositories_require_management_permission(self):
        url = self.personal_url(self.private_repository)

        self.assertEqual(self.client.get(url).status_code, 404)

        self.client.force_login(self.other_user)
        self.assertEqual(self.client.get(url).status_code, 404)

        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url).status_code, 404)

        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(url).status_code, 200)

        official_url = self.official_url(self.private_official)
        self.client.logout()
        self.assertEqual(self.client.get(official_url).status_code, 404)

        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(official_url).status_code, 200)

    def test_management_controls_are_shown_only_to_repository_managers(self):
        public_url = self.personal_url(self.public_repository)
        self.client.force_login(self.other_user)
        reader_response = self.client.get(public_url)
        self.assertNotContains(reader_response, "repository-actions")
        self.assertNotContains(reader_response, "CLI push instructions")

        self.client.force_login(self.owner)
        owner_response = self.client.get(public_url)
        self.assertContains(owner_response, "Edit")
        self.assertContains(
            owner_response,
            f'href="{reverse("repositories:edit", args=["repository-owner", "public-api"])}"',
        )
        self.assertContains(owner_response, ">Delete<")
        self.assertContains(owner_response, "CLI push instructions")
        self.assertContains(
            owner_response,
            "docker push https://registry.example.test/repository-owner/public-api:&lt;tag&gt;",
        )

        self.client.force_login(self.other_user)
        public_official_response = self.client.get(
            self.official_url(self.public_official)
        )
        self.assertNotContains(public_official_response, "repository-actions")

        self.client.force_login(self.admin)
        managed_official_response = self.client.get(
            self.official_url(self.public_official)
        )
        self.assertContains(managed_official_response, "CLI push instructions")
        self.assertContains(
            managed_official_response,
            f'href="{reverse("repositories:official_edit", args=["official-api"])}"',
        )

        private_official_response = self.client.get(
            self.official_url(self.private_official)
        )
        self.assertContains(private_official_response, "CLI push instructions")

        self.client.force_login(self.superadmin)
        superadmin_response = self.client.get(
            self.official_url(self.private_official)
        )
        self.assertContains(superadmin_response, "CLI push instructions")
