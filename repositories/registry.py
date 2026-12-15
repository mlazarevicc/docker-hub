from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from django.conf import settings
from django.utils.module_loading import import_string

from .models import Repository


@dataclass(frozen=True)
class TagMetadata:
    name: str
    digest: str | None = None
    size: int | None = None
    pushed_at: datetime | None = None


class RegistryService(ABC):
    """Read and delete tag metadata in a container registry."""

    @abstractmethod
    def list_tags(self, repository: Repository) -> list[TagMetadata]:
        """Return metadata for the given repository, or an empty list if it has no tags."""

    @abstractmethod
    def delete_tag(self, repository: Repository, name: str) -> None:
        """Remove only the named tag. An already absent tag counts as deleted."""



class RegistryError(Exception):
    """The registry could not complete the requested operation."""


def get_registry_service():
    return import_string(settings.REGISTRY_BACKEND)()
