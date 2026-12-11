import os
import stat
import tempfile
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase

from .models import BOOTSTRAP_USERNAME, PublisherBadge, User, UserRole


class UserTests(TestCase):
    def test_defaults(self):
        user = User.objects.create_user(username="example-user", password="example-password")

        self.assertEqual(user.role, UserRole.USER)
        self.assertIsNone(user.badge)
        self.assertFalse(user.must_change_password)
        self.assertTrue(user.check_password("example-password"))

    def test_valid_username(self):
        User(username="example-123").full_clean(exclude=["password"])

    def test_invalid_usernames(self):
        for username in ("", "Uppercase", "under_score", "two words", "with.dot", "č", "newline\n"):
            with self.subTest(username=username):
                with self.assertRaises(ValidationError) as error:
                    User(username=username).full_clean(exclude=["password"])
                self.assertIn("username", error.exception.message_dict)
                with self.assertRaises(IntegrityError), transaction.atomic():
                    User.objects.create(username=username)

    def test_username_is_unique_in_database(self):
        User.objects.create_user(username="unique-user")

        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user(username="unique-user")

    def test_bootstrap_username_is_reserved_for_super_admin(self):
        for role in (UserRole.USER, UserRole.ADMIN):
            with self.subTest(role=role):
                user = User(username=BOOTSTRAP_USERNAME, role=role)
                with self.assertRaises(ValidationError) as error:
                    user.full_clean(exclude=["password"])
                self.assertIn("username", error.exception.message_dict)
                with self.assertRaises(IntegrityError), transaction.atomic():
                    User.objects.create_user(username=BOOTSTRAP_USERNAME, role=role)

        user = User.objects.create_superuser(username=BOOTSTRAP_USERNAME, role=UserRole.SUPER_ADMIN)
        user.full_clean()

    def test_role_helpers(self):
        cases = (
            (UserRole.USER, False, False),
            (UserRole.ADMIN, True, False),
            (UserRole.SUPER_ADMIN, True, True),
        )
        for role, is_admin, is_superadmin in cases:
            with self.subTest(role=role):
                user = User(role=role)
                self.assertIs(user.is_admin_role, is_admin)
                self.assertIs(user.is_superadmin_role, is_superadmin)

    def test_publisher_badges(self):
        for badge in PublisherBadge:
            with self.subTest(badge=badge):
                User(username="example-user", badge=badge).full_clean(exclude=["password"])

    def test_custom_user_is_registered_in_admin(self):
        self.assertIs(get_user_model(), User)
        self.assertTrue(admin.site.is_registered(User))


class BootstrapSuperadminCommandTests(TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.password_file = Path(self.temp_dir.name) / "superadmin-password.txt"
        self.environment = patch.dict(
            os.environ, {"SUPERADMIN_PASSWORD_FILE": str(self.password_file)}
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def test_creates_superadmin_with_password_file_and_required_flag(self):
        output = StringIO()

        call_command("bootstrap_superadmin", stdout=output)

        user = User.objects.get(username=BOOTSTRAP_USERNAME)
        password = self.password_file.read_text(encoding="utf-8").rstrip("\r\n")
        self.assertTrue(user.is_superadmin_role)
        self.assertTrue(user.is_staff)
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.must_change_password)
        self.assertTrue(user.check_password(password))
        self.assertNotIn(password, output.getvalue())
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.password_file.stat().st_mode), 0o600)

    def test_repeated_invocation_does_not_create_another_account_or_overwrite_file(self):
        call_command("bootstrap_superadmin")
        original_file_contents = self.password_file.read_bytes()
        user = User.objects.get(username=BOOTSTRAP_USERNAME)
        original_password_hash = user.password
        output = StringIO()

        call_command("bootstrap_superadmin", stdout=output)

        self.assertEqual(User.objects.filter(role=UserRole.SUPER_ADMIN).count(), 1)
        self.assertEqual(self.password_file.read_bytes(), original_file_contents)
        user.refresh_from_db()
        self.assertEqual(user.password, original_password_hash)
        self.assertIn("already exists", output.getvalue())
