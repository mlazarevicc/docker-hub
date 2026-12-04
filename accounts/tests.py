from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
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
