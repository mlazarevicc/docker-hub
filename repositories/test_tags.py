from datetime import datetime, timezone

from django.db import IntegrityError, transaction
from django.test import TestCase

from .models import Repository, Tag


class TagModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.repository = Repository.objects.create(name="api", is_official=True)
        cls.other_repository = Repository.objects.create(name="worker", is_official=True)

    def test_stores_known_metadata(self):
        pushed_at = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)
        tag = Tag.objects.create(
            repository=self.repository, name="v1",
            digest="sha256:" + "a" * 64, size=1024, pushed_at=pushed_at,
        )
        tag.refresh_from_db()
        self.assertEqual(tag.digest, "sha256:" + "a" * 64)
        self.assertEqual(tag.size, 1024)
        self.assertEqual(tag.pushed_at, pushed_at)

    def test_unknown_metadata_stays_null(self):
        tag = Tag.objects.create(repository=self.repository, name="latest")
        tag.refresh_from_db()
        self.assertIsNone(tag.digest)
        self.assertIsNone(tag.size)
        self.assertIsNone(tag.pushed_at)

    def test_name_is_unique_per_repository(self):
        Tag.objects.create(repository=self.repository, name="v1")
        Tag.objects.create(repository=self.other_repository, name="v1")

        with self.assertRaises(IntegrityError), transaction.atomic():
            Tag.objects.create(repository=self.repository, name="v1")

    def test_size_cannot_be_negative(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Tag.objects.create(repository=self.repository, name="v1", size=-1)

    def test_repository_deletion_removes_its_tags(self):
        tag = Tag.objects.create(repository=self.repository, name="v1")
        other_tag = Tag.objects.create(repository=self.other_repository, name="v1")

        self.repository.delete()

        self.assertFalse(Tag.objects.filter(pk=tag.pk).exists())
        self.assertTrue(Tag.objects.filter(pk=other_tag.pk).exists())
