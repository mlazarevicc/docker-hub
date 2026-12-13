from datetime import datetime, timezone

from django.test import SimpleTestCase

from .models import Repository
from .registry import RegistryService, TagMetadata


class FakeRegistryService(RegistryService):
    def __init__(self, tags_by_repository):
        self._tags = {
            repository_id: {tag.name: tag for tag in tags}
            for repository_id, tags in tags_by_repository.items()
        }

    def list_tags(self, repository):
        return list(self._tags.get(repository.pk, {}).values())

    def delete_tag(self, repository, name):
        tags = self._tags.get(repository.pk)
        if tags is not None:
            tags.pop(name, None)


class RegistryServiceTests(SimpleTestCase):
    def setUp(self):
        self.repository = Repository(pk=1, name="api", is_official=True)
        self.other_repository = Repository(pk=2, name="worker", is_official=True)
        digest = "sha256:" + "a" * 64
        self.version = TagMetadata(
            name="v1", digest=digest, size=512,
            pushed_at=datetime(2026, 1, 1, 12, tzinfo=timezone.utc),
        )
        self.latest = TagMetadata(name="latest", digest=digest)
        self.other_version = TagMetadata(name="v1")
        self.service = FakeRegistryService({
            self.repository.pk: [self.version, self.latest],
            self.other_repository.pk: [self.other_version],
        })

    def test_listing_returns_metadata_only_from_requested_repository(self):
        self.assertCountEqual(self.service.list_tags(self.repository), [self.version, self.latest])
        self.assertEqual(self.service.list_tags(self.other_repository), [self.other_version])
        self.assertEqual(self.service.list_tags(Repository(pk=3)), [])

    def test_delete_preserves_tags_sharing_the_digest_and_other_repositories(self):
        self.service.delete_tag(self.repository, self.version.name)

        self.assertEqual(self.service.list_tags(self.repository), [self.latest])
        self.assertEqual(self.service.list_tags(self.other_repository), [self.other_version])

    def test_delete_can_be_retried(self):
        self.service.delete_tag(self.repository, "v1")
        self.service.delete_tag(self.repository, "v1")

        self.assertEqual(self.service.list_tags(self.repository), [self.latest])
