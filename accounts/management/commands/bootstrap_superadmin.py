import os
import secrets
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from accounts.models import BOOTSTRAP_USERNAME, User, UserRole


def _password_file_path():
    configured_path = os.environ.get("SUPERADMIN_PASSWORD_FILE")
    if configured_path:
        return Path(configured_path).expanduser()
    return Path(settings.BASE_DIR) / "passwords" / "superadmin-password.txt"


def _read_password_file(path):
    if os.name != "nt":
        try:
            path.chmod(0o600)
        except OSError as error:
            raise CommandError(f"Cannot restrict permissions on {path}: {error}") from error

    try:
        password = path.read_text(encoding="utf-8").rstrip("\r\n")
    except OSError as error:
        raise CommandError(
            f"Cannot read the existing bootstrap password file {path}: {error}"
        ) from error

    if not password:
        raise CommandError(f"The existing bootstrap password file {path} is empty.")
    return password


def _write_password_file(path, password):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError as error:
        raise CommandError(f"Cannot create bootstrap password file {path}: {error}") from error

    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as password_file:
            password_file.write(f"{password}\n")
            password_file.flush()
            os.fsync(password_file.fileno())
        if os.name != "nt":
            path.chmod(0o600)
    except OSError as error:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError as cleanup_error:
            raise CommandError(
                f"Cannot remove incomplete bootstrap password file {path}: {cleanup_error}"
            ) from cleanup_error
        raise CommandError(
            f"Cannot securely write bootstrap password file {path}: {error}"
        ) from error


class Command(BaseCommand):
    help = "Create the initial super administrator and save its password once."

    def handle(self, *args, **options):
        password_file = _password_file_path()

        with transaction.atomic():
            try:
                User.objects.get(username=BOOTSTRAP_USERNAME)
            except User.DoesNotExist:
                password = (
                    _read_password_file(password_file)
                    if password_file.exists()
                    else secrets.token_urlsafe(32)
                )
                try:
                    with transaction.atomic():
                        User.objects.create_superuser(
                            username=BOOTSTRAP_USERNAME,
                            password=password,
                            role=UserRole.SUPER_ADMIN,
                            must_change_password=True,
                        )
                except IntegrityError:
                    if not User.objects.filter(username=BOOTSTRAP_USERNAME).exists():
                        raise
                    self.stdout.write("Super administrator already exists; no changes made.")
                    return

                if not password_file.exists():
                    _write_password_file(password_file, password)

                self.stdout.write(
                    f"Created super administrator; password saved to {password_file}."
                )
                return

        self.stdout.write("Super administrator already exists; no changes made.")
