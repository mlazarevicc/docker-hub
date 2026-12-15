from django.core.management.base import BaseCommand, CommandError

from repositories.models import Repository
from repositories.registry import RegistryError, get_registry_service
from repositories.tag_sync import refresh_repository_tags


class Command(BaseCommand):
    help = "Refresh tag metadata for a repository from Harbor."

    def add_arguments(self, parser):
        parser.add_argument("repository")

    def handle(self, *args, **options):
        name = options["repository"]
        owner, separator, short_name = name.partition("/")
        lookup = (
            {"is_official": False, "owner__username": owner, "name": short_name}
            if separator else {"is_official": True, "name": name}
        )
        try:
            repository = Repository.objects.get(**lookup)
            refresh_repository_tags(repository, get_registry_service())
        except Repository.DoesNotExist as error:
            raise CommandError("Repository does not exist.") from error
        except RegistryError as error:
            raise CommandError(str(error)) from error
