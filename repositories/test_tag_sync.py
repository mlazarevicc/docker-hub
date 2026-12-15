from unittest.mock import Mock

from django.test import TestCase

from .models import Repository, Tag
from .registry import RegistryService, TagMetadata
from .tag_sync import refresh_repository_tags


class TagMirrorTests(TestCase):
    def setUp(self):
        self.repository = Repository.objects.create(name="official", is_official=True)
        self.registry = Mock(spec=RegistryService)

    def test_refresh_updates_existing_tags_and_removes_stale_tags(self):
        current = Tag.objects.create(repository=self.repository, name="latest", size=4)
        Tag.objects.create(repository=self.repository, name="stale")
        other = Repository.objects.create(name="other", is_official=True)
        untouched = Tag.objects.create(repository=other, name="stale")
        self.registry.list_tags.return_value = [
            TagMetadata("latest", size=8),
            TagMetadata("v2"),
        ]

        refresh_repository_tags(self.repository, self.registry)

        current.refresh_from_db()
        self.assertEqual(current.size, 8)
        self.assertCountEqual(self.repository.tags.values_list("name", flat=True), ["latest", "v2"])
        self.assertTrue(Tag.objects.filter(pk=untouched.pk).exists())

    def test_registry_failure_keeps_existing_mirror(self):
        tag = Tag.objects.create(repository=self.repository, name="latest")
        self.registry.list_tags.side_effect = TimeoutError

        with self.assertRaises(TimeoutError):
            refresh_repository_tags(self.repository, self.registry)

        self.assertTrue(Tag.objects.filter(pk=tag.pk).exists())

    def test_confirmed_empty_repository_clears_mirror(self):
        Tag.objects.create(repository=self.repository, name="latest")
        self.registry.list_tags.return_value = []

        refresh_repository_tags(self.repository, self.registry)

        self.assertFalse(self.repository.tags.exists())
