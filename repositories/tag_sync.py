from django.db import transaction

from .models import Repository, Tag
from .registry import RegistryService


@transaction.atomic
def refresh_repository_tags(repository: Repository, registry: RegistryService) -> None:
    """Replace the mirror only after a complete registry snapshot."""
    repository = Repository.objects.select_for_update().get(pk=repository.pk)
    metadata = registry.list_tags(repository)
    tags = [
        Tag(
            repository=repository,
            name=tag.name,
            digest=tag.digest,
            size=tag.size,
            pushed_at=tag.pushed_at,
        )
        for tag in metadata
    ]
    Tag.objects.bulk_create(
        tags,
        update_conflicts=True,
        unique_fields=["repository", "name"],
        update_fields=["digest", "size", "pushed_at"],
    )
    Tag.objects.filter(repository=repository).exclude(name__in=[tag.name for tag in tags]).delete()
