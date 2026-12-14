import os
import stat
import tempfile
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth import SESSION_KEY, get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.http import HttpResponse
from django.test import Client, TestCase, override_settings
from django.urls import include, path

from core.views import home

from .forms import (
    AdministratorCreationForm,
    BadgeAssignmentForm,
    RegistrationForm,
    UserProfileForm,
)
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

    def test_email_is_unique_in_database(self):
        User.objects.create_user(username="email-user", email="person@example.com")

        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user(
                username="another-email-user",
                email="person@example.com",
            )

        with self.assertRaises(IntegrityError), transaction.atomic():
            User.objects.create_user(
                username="case-variant-email-user",
                email="PERSON@example.com",
            )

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


class RegistrationFormTests(TestCase):
    def valid_data(self, **overrides):
        return {
            "username": "new-user",
            "email": "new@example.com",
            "password1": "Correct-Horse-Battery-987!",
            "password2": "Correct-Horse-Battery-987!",
            **overrides,
        }

    def test_valid_form_creates_regular_user_without_badge(self):
        form = RegistrationForm(self.valid_data())

        self.assertTrue(form.is_valid(), form.errors)
        user = form.save()

        self.assertEqual(user.username, "new-user")
        self.assertEqual(user.email, "new@example.com")
        self.assertEqual(user.role, UserRole.USER)
        self.assertIsNone(user.badge)
        self.assertTrue(user.check_password("Correct-Horse-Battery-987!"))

    def test_email_is_required_and_must_be_valid_and_unique(self):
        form = RegistrationForm(self.valid_data(email=""))
        self.assertFalse(form.is_valid())
        self.assertIn("email", form.errors)

        form = RegistrationForm(self.valid_data(email="not-an-email"))
        self.assertFalse(form.is_valid())
        self.assertIn("email", form.errors)

        User.objects.create_user(
            username="existing-user",
            email="existing@example.com",
            password=PASSWORD,
        )
        form = RegistrationForm(self.valid_data(email="EXISTING@example.com"))
        self.assertFalse(form.is_valid())
        self.assertIn("already exists", str(form.errors["email"]))

    def test_username_format_and_uniqueness_are_validated(self):
        form = RegistrationForm(self.valid_data(username="Invalid_User"))
        self.assertFalse(form.is_valid())
        self.assertIn(
            "lowercase letters, digits, and hyphens",
            str(form.errors["username"]),
        )

        User.objects.create_user(username="taken-user", password=PASSWORD)
        form = RegistrationForm(self.valid_data(username="taken-user"))
        self.assertFalse(form.is_valid())
        self.assertIn("already exists", str(form.errors["username"]))

    def test_password_confirmation_and_password_validators_are_enforced(self):
        form = RegistrationForm(
            self.valid_data(password2="Different-Horse-Battery-987!")
        )
        self.assertFalse(form.is_valid())
        self.assertIn("password2", form.errors)

        for password in ("123", "password"):
            with self.subTest(password=password):
                form = RegistrationForm(
                    self.valid_data(password1=password, password2=password)
                )
                self.assertFalse(form.is_valid())
                self.assertIn("password2", form.errors)

    def test_role_and_badge_are_not_form_fields_or_user_controlled(self):
        form = RegistrationForm(
            self.valid_data(
                role=UserRole.ADMIN,
                badge=PublisherBadge.VERIFIED_PUBLISHER,
            )
        )

        self.assertTrue(form.is_valid(), form.errors)
        self.assertNotIn("role", form.fields)
        self.assertNotIn("badge", form.fields)
        user = form.save()

        self.assertEqual(user.role, UserRole.USER)
        self.assertIsNone(user.badge)


class UserProfileFormTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="profile-user",
            email="profile@example.com",
            password=PASSWORD,
            first_name="Initial",
            last_name="Name",
        )

    def test_only_email_is_editable(self):
        form = UserProfileForm(
            {
                "email": "updated@example.com",
                "first_name": "Changed",
                "last_name": "Name",
                "username": "different-user",
                "role": UserRole.ADMIN,
                "badge": PublisherBadge.VERIFIED_PUBLISHER,
            },
            instance=self.user,
        )

        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(set(form.fields), {"email"})
        updated_user = form.save()

        self.assertEqual(updated_user.email, "updated@example.com")
        self.assertEqual(updated_user.first_name, "Initial")
        self.assertEqual(updated_user.last_name, "Name")
        self.assertEqual(updated_user.username, "profile-user")
        self.assertEqual(updated_user.role, UserRole.USER)
        self.assertIsNone(updated_user.badge)

    def test_email_is_required_valid_and_case_insensitively_unique(self):
        other_user = User.objects.create_user(
            username="other-profile-user",
            email="taken@example.com",
            password=PASSWORD,
        )

        for email in ("", "not-an-email", "TAKEN@example.com"):
            with self.subTest(email=email):
                form = UserProfileForm({"email": email}, instance=self.user)
                self.assertFalse(form.is_valid())
                self.assertIn("email", form.errors)

        unchanged_case = UserProfileForm(
            {"email": "PROFILE@example.com"}, instance=self.user
        )
        self.assertTrue(unchanged_case.is_valid(), unchanged_case.errors)
        self.assertEqual(other_user.email, "taken@example.com")


class BadgeAssignmentFormTests(TestCase):
    def test_accepts_each_badge_and_none(self):
        for value in ("VERIFIED_PUBLISHER", "SPONSORED_OSS", ""):
            with self.subTest(value=value):
                form = BadgeAssignmentForm({"badge": value})
                self.assertTrue(form.is_valid(), form.errors)
                self.assertEqual(form.cleaned_data["badge"], value)

    def test_rejects_unknown_badges(self):
        form = BadgeAssignmentForm({"badge": "ADMIN"})

        self.assertFalse(form.is_valid())
        self.assertIn("badge", form.errors)


class AdministratorCreationFormTests(TestCase):
    def valid_data(self, **overrides):
        return {
            "username": "new-admin",
            "email": "new-admin@example.com",
            "password1": "Correct-Horse-Battery-987!",
            "password2": "Correct-Horse-Battery-987!",
            **overrides,
        }

    def test_creates_admin_with_required_password_change_and_no_privilege_fields(self):
        form = AdministratorCreationForm(
            self.valid_data(
                role=UserRole.SUPER_ADMIN,
                must_change_password=False,
            )
        )

        self.assertTrue(form.is_valid(), form.errors)
        self.assertNotIn("role", form.fields)
        self.assertNotIn("must_change_password", form.fields)
        administrator = form.save()

        self.assertEqual(administrator.role, UserRole.ADMIN)
        self.assertTrue(administrator.must_change_password)
        self.assertIsNone(administrator.badge)
        self.assertTrue(
            administrator.check_password("Correct-Horse-Battery-987!")
        )

    def test_username_email_and_password_are_validated(self):
        User.objects.create_user(
            username="existing-admin",
            email="existing@example.com",
            password=PASSWORD,
            role=UserRole.ADMIN,
        )

        for data, field in (
            (self.valid_data(username="Invalid_User"), "username"),
            (self.valid_data(username="existing-admin"), "username"),
            (self.valid_data(email="EXISTING@example.com"), "email"),
            (self.valid_data(email="not-an-email"), "email"),
            (self.valid_data(password1="weak", password2="weak"), "password2"),
            (
                self.valid_data(password2="Different-Horse-Battery-987!"),
                "password2",
            ),
        ):
            with self.subTest(field=field, data=data):
                form = AdministratorCreationForm(data)
                self.assertFalse(form.is_valid())
                self.assertIn(field, form.errors)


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


@login_required
def protected_page(request):
    return HttpResponse("protected content")


def static_asset(request, asset_path):
    return HttpResponse("static content")


# URLconf used by the login tests: the real accounts routes plus one page that
# requires authentication, because no protected page exists in the app yet.
urlpatterns = [
    path("", home, name="home"),
    path("", include("accounts.urls")),
    path("repositories/", include("repositories.urls")),
    path("protected/", protected_page, name="protected"),
    path("api/token/", protected_page, name="token_issuance"),
    path("static/<path:asset_path>", static_asset, name="static_asset"),
    path("admin/", admin.site.urls),
]

PASSWORD = "example-password-123"
GENERIC_LOGIN_ERROR = "Invalid username or password."


def is_logged_in(client):
    return SESSION_KEY in client.session


@override_settings(ROOT_URLCONF="accounts.tests")
class LoginTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="login-user", password=PASSWORD)

    def post_login(self, username="login-user", password=PASSWORD, query="", **extra):
        return self.client.post(
            f"/login/{query}",
            {"username": username, "password": password, **extra},
        )

    def test_login_page_renders_form_for_anonymous_user(self):
        response = self.client.get("/login/")

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/login.html")
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'name="password"')
        self.assertContains(response, "csrfmiddlewaretoken")

    def test_successful_login_redirects_home(self):
        response = self.post_login()

        self.assertRedirects(response, "/", fetch_redirect_response=False)
        self.assertTrue(is_logged_in(self.client))
        self.assertEqual(self.client.session[SESSION_KEY], str(self.user.pk))

    def test_login_redirects_to_requested_page_in_query_string(self):
        response = self.post_login(query="?next=/protected/")

        self.assertRedirects(response, "/protected/", fetch_redirect_response=False)
        self.assertTrue(is_logged_in(self.client))

    def test_login_redirects_to_requested_page_in_hidden_field(self):
        page = self.client.get("/login/?next=/protected/")
        self.assertContains(page, '<input type="hidden" name="next" value="/protected/">')

        response = self.post_login(next="/protected/")

        self.assertRedirects(response, "/protected/", fetch_redirect_response=False)

    def test_wrong_password_shows_generic_error(self):
        response = self.post_login(password="wrong-password")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, GENERIC_LOGIN_ERROR)
        self.assertFalse(is_logged_in(self.client))

    def test_error_does_not_reveal_whether_username_exists(self):
        wrong_password = self.post_login(password="wrong-password")
        unknown_user = self.post_login(username="nobody-here", password="wrong-password")

        self.assertEqual(wrong_password.status_code, unknown_user.status_code)
        self.assertEqual(
            wrong_password.context["form"].non_field_errors(),
            unknown_user.context["form"].non_field_errors(),
        )
        self.assertContains(unknown_user, GENERIC_LOGIN_ERROR)
        self.assertNotContains(unknown_user, "does not exist")
        self.assertFalse(is_logged_in(self.client))

    def test_inactive_user_gets_the_same_generic_error(self):
        User.objects.create_user(username="inactive-user", password=PASSWORD, is_active=False)

        response = self.post_login(username="inactive-user")

        self.assertContains(response, GENERIC_LOGIN_ERROR)
        self.assertFalse(is_logged_in(self.client))

    def test_empty_fields_are_rejected(self):
        response = self.client.post("/login/", {"username": "", "password": ""})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This field is required.")
        self.assertFalse(is_logged_in(self.client))

    def test_external_next_urls_are_ignored(self):
        for target in (
            "https://evil.example/",
            "http://evil.example/steal",
            "//evil.example/",
            "javascript:alert(1)",
            "https:evil.example",
        ):
            for place in ("query", "field"):
                with self.subTest(target=target, place=place):
                    client = Client()
                    if place == "query":
                        response = client.post(
                            "/login/", {"username": "login-user", "password": PASSWORD},
                            QUERY_STRING=f"next={target}",
                        )
                    else:
                        response = client.post(
                            "/login/",
                            {"username": "login-user", "password": PASSWORD, "next": target},
                        )

                    self.assertRedirects(response, "/", fetch_redirect_response=False)
                    self.assertTrue(is_logged_in(client))

    def test_login_page_does_not_echo_unsafe_next_into_a_redirect(self):
        response = self.client.get("/login/", {"next": "https://evil.example/"})

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'value="https://evil.example/"')

    def test_authenticated_user_is_redirected_away_from_login_page(self):
        self.client.force_login(self.user)

        response = self.client.get("/login/")

        self.assertRedirects(response, "/", fetch_redirect_response=False)

    def test_authenticated_user_with_external_next_is_sent_home(self):
        self.client.force_login(self.user)

        response = self.client.get("/login/", {"next": "https://evil.example/"})

        self.assertRedirects(response, "/", fetch_redirect_response=False)

    def test_protected_page_redirects_anonymous_user_to_login(self):
        response = self.client.get("/protected/")

        self.assertRedirects(
            response, "/login/?next=/protected/", fetch_redirect_response=False
        )

    def test_login_after_protected_page_returns_to_it(self):
        login_url = self.client.get("/protected/")["Location"]

        response = self.client.post(
            login_url, {"username": "login-user", "password": PASSWORD}, follow=True
        )

        self.assertEqual(response.redirect_chain[-1][0], "/protected/")
        self.assertContains(response, "protected content")

    def test_logged_in_user_can_open_protected_page(self):
        self.client.force_login(self.user)

        self.assertContains(self.client.get("/protected/"), "protected content")

    def test_login_is_csrf_protected(self):
        client = Client(enforce_csrf_checks=True)

        response = client.post("/login/", {"username": "login-user", "password": PASSWORD})

        self.assertEqual(response.status_code, 403)
        self.assertFalse(is_logged_in(client))


@override_settings(ROOT_URLCONF="accounts.tests")
class RegistrationViewTests(TestCase):
    registration_data = {
        "username": "registered-user",
        "email": "registered@example.com",
        "password1": "Correct-Horse-Battery-987!",
        "password2": "Correct-Horse-Battery-987!",
    }

    def test_anonymous_user_can_open_registration_page(self):
        response = self.client.get("/register/")

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/register.html")
        for field in ("username", "email", "password1", "password2"):
            with self.subTest(field=field):
                self.assertContains(response, f'name="{field}"')

    def test_successful_registration_redirects_to_login_with_message(self):
        response = self.client.post("/register/", self.registration_data)

        self.assertRedirects(response, "/login/", fetch_redirect_response=False)
        self.assertFalse(is_logged_in(self.client))
        user = User.objects.get(username="registered-user")
        self.assertEqual(user.email, "registered@example.com")
        self.assertEqual(user.role, UserRole.USER)
        self.assertIsNone(user.badge)

        login_page = self.client.get("/login/")
        self.assertContains(
            login_page,
            "Your account has been created. You can now log in.",
        )

    def test_failed_registration_shows_validation_error_without_creating_user(self):
        response = self.client.post(
            "/register/",
            {**self.registration_data, "username": "Invalid_User"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].has_error("username"))
        self.assertEqual(User.objects.count(), 0)

    def test_authenticated_user_is_redirected_away_from_registration(self):
        user = User.objects.create_user(
            username="authenticated-user",
            password=PASSWORD,
        )
        self.client.force_login(user)

        response = self.client.get("/register/")

        self.assertRedirects(response, "/", fetch_redirect_response=False)


@override_settings(ROOT_URLCONF="accounts.tests")
class UserProfileIntegrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username="profile-owner",
            email="owner@example.com",
            password=PASSWORD,
            first_name="Profile",
            last_name="Owner",
            badge=PublisherBadge.VERIFIED_PUBLISHER,
        )
        cls.admin = User.objects.create_user(
            username="profile-admin",
            email="admin@example.com",
            password=PASSWORD,
            role=UserRole.ADMIN,
        )
        cls.superadmin = User.objects.create_superuser(
            username="profile-superadmin",
            email="superadmin@example.com",
            password=PASSWORD,
            role=UserRole.SUPER_ADMIN,
            must_change_password=False,
        )
        cls.other_user = User.objects.create_user(
            username="another-owner",
            email="another@example.com",
            password=PASSWORD,
        )

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get("/profile/")

        self.assertRedirects(
            response,
            "/login/?next=/profile/",
            fetch_redirect_response=False,
        )

    def test_user_can_view_own_profile_and_password_change_link(self):
        self.client.force_login(self.user)

        response = self.client.get("/profile/")

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/profile.html")
        self.assertContains(response, "profile-owner")
        self.assertContains(response, "owner@example.com")
        self.assertContains(response, "User")
        self.assertContains(response, "Verified Publisher")
        self.assertContains(response, str(self.user.date_joined.year))
        self.assertContains(response, 'href="/change-password/"')
        self.assertContains(response, "Change password")
        self.assertContains(response, '<summary class="profile-edit-trigger">')
        self.assertNotContains(response, '<details class="profile-editor" open>')
        self.assertContains(
            response,
            'aria-hidden="true" focusable="false" viewBox="0 0 24 24"',
        )
        self.assertNotContains(response, 'name="first_name"')
        self.assertNotContains(response, 'name="last_name"')

    def test_admin_can_view_profile_and_open_password_change_page(self):
        for account in (self.user, self.admin, self.superadmin):
            with self.subTest(username=account.username):
                self.client.force_login(account)

                profile_response = self.client.get("/profile/")
                password_response = self.client.get("/change-password/")

                self.assertEqual(profile_response.status_code, 200)
                self.assertContains(profile_response, account.username)
                self.assertEqual(password_response.status_code, 200)
                self.assertTemplateUsed(password_response, "accounts/password_change.html")

    def test_user_can_edit_email_only(self):
        self.client.force_login(self.user)

        response = self.client.post(
            "/profile/",
            {
                "email": "new-owner@example.com",
                "first_name": "Changed",
                "last_name": "Name",
            },
        )

        self.assertRedirects(response, "/profile/", fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "new-owner@example.com")
        self.assertEqual(self.user.first_name, "Profile")
        self.assertEqual(self.user.last_name, "Owner")

    def test_admin_can_edit_own_profile_without_editing_another_account(self):
        self.client.force_login(self.admin)

        response = self.client.post(
            "/profile/",
            {
                "email": "updated-admin@example.com",
            },
        )

        self.assertRedirects(response, "/profile/", fetch_redirect_response=False)
        self.admin.refresh_from_db()
        self.user.refresh_from_db()
        self.assertEqual(self.admin.email, "updated-admin@example.com")
        self.assertEqual(self.admin.role, UserRole.ADMIN)
        self.assertEqual(self.user.email, "owner@example.com")

    def test_duplicate_email_is_shown_as_a_form_error(self):
        self.client.force_login(self.user)

        response = self.client.post(
            "/profile/",
            {
                "email": "ADMIN@example.com",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<details class="profile-editor" open>')
        self.assertFormError(
            response.context["form"],
            "email",
            "An account with this email address already exists.",
        )
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "owner@example.com")
        self.assertEqual(self.user.first_name, "Profile")

    def test_profile_route_always_uses_current_user_and_rejects_targeted_routes(self):
        self.client.force_login(self.user)

        response = self.client.get("/profile/", {"user_id": self.other_user.pk})
        targeted_response = self.client.get(f"/profile/{self.other_user.pk}/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "profile-owner")
        self.assertNotContains(response, "another-owner")
        self.assertEqual(targeted_response.status_code, 404)

    def test_posted_privilege_fields_cannot_change_account_identity(self):
        self.client.force_login(self.user)

        response = self.client.post(
            "/profile/",
            {
                "email": "safe-owner@example.com",
                "first_name": "New",
                "last_name": "Name",
                "username": "another-owner",
                "role": UserRole.ADMIN,
                "badge": PublisherBadge.SPONSORED_OSS,
            },
        )

        self.assertRedirects(response, "/profile/", fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "profile-owner")
        self.assertEqual(self.user.role, UserRole.USER)
        self.assertEqual(self.user.badge, PublisherBadge.VERIFIED_PUBLISHER)
        self.assertEqual(self.user.first_name, "Profile")
        self.assertEqual(self.user.last_name, "Owner")


@override_settings(ROOT_URLCONF="accounts.tests")
class AdministratorManagementIntegrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username="administrator-page-user",
            email="user@example.com",
            password=PASSWORD,
        )
        cls.admin = User.objects.create_user(
            username="listed-admin",
            email="admin@example.com",
            password=PASSWORD,
            role=UserRole.ADMIN,
        )
        cls.superadmin = User.objects.create_superuser(
            username="administrator-page-superadmin",
            email="superadmin@example.com",
            password=PASSWORD,
            role=UserRole.SUPER_ADMIN,
            must_change_password=False,
        )

    def valid_data(self, **overrides):
        return {
            "username": "created-admin",
            "email": "created-admin@example.com",
            "password1": "Correct-Horse-Battery-987!",
            "password2": "Correct-Horse-Battery-987!",
            **overrides,
        }

    def test_anonymous_users_are_redirected_for_get_and_post(self):
        get_response = self.client.get("/administrators/")
        post_response = self.client.post(
            "/administrators/", self.valid_data()
        )

        self.assertRedirects(
            get_response,
            "/login/?next=/administrators/",
            fetch_redirect_response=False,
        )
        self.assertRedirects(
            post_response,
            "/login/?next=/administrators/",
            fetch_redirect_response=False,
        )
        self.assertFalse(User.objects.filter(username="created-admin").exists())

    def test_regular_users_and_admins_cannot_get_or_post(self):
        for account in (self.user, self.admin):
            with self.subTest(role=account.role):
                self.client.force_login(account)
                get_response = self.client.get("/administrators/")
                post_response = self.client.post(
                    "/administrators/", self.valid_data()
                )

                self.assertEqual(get_response.status_code, 403)
                self.assertEqual(post_response.status_code, 403)
                self.assertFalse(
                    User.objects.filter(username="created-admin").exists()
                )

    def test_superadmin_sees_administrator_list(self):
        self.client.force_login(self.superadmin)

        response = self.client.get("/administrators/")

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "accounts/administrator_management.html"
        )
        self.assertContains(response, "listed-admin")
        self.assertContains(response, "admin@example.com")
        self.assertNotContains(response, "administrator-page-user")
        self.assertNotContains(response, "administrator-page-superadmin")

    def test_superadmin_can_create_admin_and_creation_is_logged(self):
        self.client.force_login(self.superadmin)

        with self.assertLogs("accounts.views", level="INFO") as log_output:
            response = self.client.post(
                "/administrators/", self.valid_data()
            )

        self.assertRedirects(
            response, "/administrators/", fetch_redirect_response=False
        )
        administrator = User.objects.get(username="created-admin")
        self.assertEqual(administrator.email, "created-admin@example.com")
        self.assertEqual(administrator.role, UserRole.ADMIN)
        self.assertTrue(administrator.must_change_password)
        self.assertTrue(
            administrator.check_password("Correct-Horse-Battery-987!")
        )
        self.assertIn(
            f"user_id={administrator.pk}", "\n".join(log_output.output)
        )
        self.assertNotIn(
            "Correct-Horse-Battery-987!", "\n".join(log_output.output)
        )

    def test_superadmin_sees_validation_errors_and_no_account_is_created(self):
        self.client.force_login(self.superadmin)

        response = self.client.post(
            "/administrators/",
            self.valid_data(
                email="ADMIN@example.com",
                password1="weak",
                password2="weak",
            ),
        )

        self.assertEqual(response.status_code, 200)
        self.assertFormError(
            response.context["form"],
            "email",
            "An account with this email address already exists.",
        )
        self.assertIn("password2", response.context["form"].errors)
        self.assertFalse(User.objects.filter(username="created-admin").exists())


@override_settings(ROOT_URLCONF="accounts.tests")
class RegularUserListIntegrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.regular_user = User.objects.create_user(
            username="directory-owner",
            email="owner@example.com",
            password=PASSWORD,
        )
        cls.admin = User.objects.create_user(
            username="directory-admin",
            email="admin@example.com",
            password=PASSWORD,
            role=UserRole.ADMIN,
        )
        cls.superadmin = User.objects.create_superuser(
            username="directory-superadmin",
            email="superadmin@example.com",
            password=PASSWORD,
            role=UserRole.SUPER_ADMIN,
            must_change_password=False,
        )
        for index in range(27):
            User.objects.create_user(
                username=f"directory-user-{index:02}",
                email=f"member-{index:02}@example.com",
                password=PASSWORD,
                badge=(
                    PublisherBadge.VERIFIED_PUBLISHER
                    if index == 7
                    else None
                ),
            )

    def test_admin_and_superadmin_can_open_regular_user_list(self):
        for account in (self.admin, self.superadmin):
            with self.subTest(role=account.role):
                self.client.force_login(account)
                response = self.client.get("/users/")

                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, "accounts/user_list.html")

    def test_anonymous_user_is_redirected_and_regular_user_is_denied(self):
        anonymous_response = self.client.get("/users/")
        self.assertRedirects(
            anonymous_response,
            "/login/?next=/users/",
            fetch_redirect_response=False,
        )

        self.client.force_login(self.regular_user)
        regular_user_response = self.client.get("/users/")
        self.assertEqual(regular_user_response.status_code, 403)

    def test_username_and_email_search_match_case_insensitive_substrings(self):
        self.client.force_login(self.admin)

        username_response = self.client.get("/users/", {"q": "USER-07"})
        self.assertContains(username_response, "directory-user-07")
        self.assertNotContains(username_response, "directory-user-08")

        email_response = self.client.get(
            "/users/", {"q": "MBER-08@EXAMPLE"}
        )
        self.assertContains(email_response, "directory-user-08")
        self.assertNotContains(email_response, "directory-user-07")

    def test_pagination_shows_25_users_and_preserves_search(self):
        self.client.force_login(self.admin)

        first_page = self.client.get("/users/", {"q": "directory-user"})

        self.assertEqual(first_page.context["page_obj"].number, 1)
        self.assertEqual(
            len(first_page.context["page_obj"].object_list), 25
        )
        self.assertEqual(first_page.context["paginator"].count, 27)
        self.assertContains(
            first_page, 'href="?q=directory-user&amp;page=2"'
        )

        second_page = self.client.get(
            "/users/", {"q": "directory-user", "page": "2"}
        )

        self.assertEqual(second_page.context["page_obj"].number, 2)
        self.assertEqual(
            len(second_page.context["page_obj"].object_list), 2
        )
        self.assertEqual(second_page.context["search_query"], "directory-user")
        self.assertContains(second_page, "directory-user-25")
        self.assertContains(second_page, "directory-user-26")

    def test_list_shows_required_fields_and_excludes_admin_roles(self):
        self.client.force_login(self.admin)

        response = self.client.get("/users/")

        self.assertContains(response, "directory-user-07")
        self.assertContains(response, "member-07@example.com")
        self.assertContains(response, "Verified Publisher")
        self.assertContains(response, str(self.regular_user.date_joined.year))
        self.assertNotContains(response, "directory-admin")
        self.assertNotContains(response, "directory-superadmin")
        self.assertContains(response, 'name="badge"')
        self.assertContains(response, "Verified Publisher")
        self.assertContains(response, "Sponsored OSS")

    def test_admin_can_assign_replace_and_remove_badges_with_audit_logs(self):
        self.client.force_login(self.admin)
        changes = (
            ("VERIFIED_PUBLISHER", None, "VERIFIED_PUBLISHER"),
            ("SPONSORED_OSS", "VERIFIED_PUBLISHER", "SPONSORED_OSS"),
            ("", "SPONSORED_OSS", "None"),
        )

        for badge, old_badge, new_badge in changes:
            with self.subTest(badge=badge):
                with self.assertLogs("accounts.views", level="INFO") as logs:
                    response = self.client.post(
                        f"/users/{self.regular_user.pk}/badge/"
                        "?q=directory-owner&page=2",
                        {"badge": badge},
                    )

                self.assertRedirects(
                    response,
                    "/users/?q=directory-owner&page=2",
                    fetch_redirect_response=False,
                )
                self.regular_user.refresh_from_db()
                expected_badge = badge or None
                self.assertEqual(self.regular_user.badge, expected_badge)
                log_message = "\n".join(logs.output)
                self.assertIn(f"actor_id={self.admin.pk}", log_message)
                self.assertIn(
                    f"target_user_id={self.regular_user.pk}", log_message
                )
                self.assertIn(f"old_badge={old_badge or 'None'}", log_message)
                self.assertIn(f"new_badge={new_badge}", log_message)

    def test_regular_users_cannot_change_their_own_or_other_badges(self):
        target = User.objects.get(username="directory-user-07")
        self.client.force_login(self.regular_user)

        own_response = self.client.post(
            f"/users/{self.regular_user.pk}/badge/",
            {"badge": "VERIFIED_PUBLISHER"},
        )
        other_response = self.client.post(
            f"/users/{target.pk}/badge/",
            {"badge": "SPONSORED_OSS"},
        )

        self.assertEqual(own_response.status_code, 403)
        self.assertEqual(other_response.status_code, 403)
        self.regular_user.refresh_from_db()
        target.refresh_from_db()
        self.assertIsNone(self.regular_user.badge)
        self.assertEqual(target.badge, PublisherBadge.VERIFIED_PUBLISHER)

    def test_anonymous_users_are_redirected_and_nonregular_targets_are_hidden(self):
        anonymous_response = self.client.post(
            f"/users/{self.regular_user.pk}/badge/",
            {"badge": "VERIFIED_PUBLISHER"},
        )
        self.assertRedirects(
            anonymous_response,
            f"/login/?next=/users/{self.regular_user.pk}/badge/",
            fetch_redirect_response=False,
        )

        self.client.force_login(self.admin)
        admin_target_response = self.client.post(
            f"/users/{self.admin.pk}/badge/",
            {"badge": "VERIFIED_PUBLISHER"},
        )
        invalid_badge_response = self.client.post(
            f"/users/{self.regular_user.pk}/badge/",
            {"badge": "ADMIN"},
            follow=True,
        )

        self.assertEqual(admin_target_response.status_code, 404)
        self.assertContains(invalid_badge_response, "Select a valid badge.")
        self.regular_user.refresh_from_db()
        self.assertIsNone(self.regular_user.badge)


@override_settings(ROOT_URLCONF="accounts.tests")
class LogoutTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="logout-user", password=PASSWORD)

    def test_logout_with_post_ends_session_and_redirects_home(self):
        self.client.force_login(self.user)

        response = self.client.post("/logout/")

        self.assertRedirects(response, "/", fetch_redirect_response=False)
        self.assertFalse(is_logged_in(self.client))
        self.assertRedirects(
            self.client.get("/protected/"),
            "/login/?next=/protected/",
            fetch_redirect_response=False,
        )

    def test_logout_with_get_is_not_allowed_and_keeps_the_session(self):
        self.client.force_login(self.user)

        response = self.client.get("/logout/")

        self.assertEqual(response.status_code, 405)
        self.assertTrue(is_logged_in(self.client))

    def test_logout_is_csrf_protected(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)

        response = client.post("/logout/")

        self.assertEqual(response.status_code, 403)
        self.assertTrue(is_logged_in(client))

    def test_logout_as_anonymous_user_redirects_home(self):
        response = self.client.post("/logout/")

        self.assertRedirects(response, "/", fetch_redirect_response=False)

    def test_login_then_logout_round_trip(self):
        self.client.post("/login/", {"username": "logout-user", "password": PASSWORD})
        self.assertTrue(is_logged_in(self.client))

        self.client.post("/logout/")

        self.assertFalse(is_logged_in(self.client))
        self.assertContains(self.client.get("/"), 'href="/login/">Login</a>')


@override_settings(ROOT_URLCONF="accounts.tests")
class FirstLoginPasswordChangeIntegrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_superuser(
            username=BOOTSTRAP_USERNAME,
            password=PASSWORD,
            role=UserRole.SUPER_ADMIN,
            must_change_password=True,
        )

    def test_superadmin_is_redirected_from_every_non_exempt_page(self):
        self.client.force_login(self.user)

        for path in ("/", "/protected/", "/api/token/", "/admin/", "/login/"):
            with self.subTest(path=path):
                response = self.client.get(path)

                self.assertRedirects(
                    response,
                    "/change-password/",
                    fetch_redirect_response=False,
                )

    def test_change_password_and_logout_remain_accessible(self):
        self.client.force_login(self.user)

        response = self.client.get("/change-password/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="old_password"')
        self.assertContains(response, 'name="new_password1"')
        self.assertContains(response, 'name="new_password2"')

        response = self.client.post("/logout/")
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        self.assertFalse(is_logged_in(self.client))

    def test_static_assets_remain_accessible(self):
        self.client.force_login(self.user)

        response = self.client.get("/static/core/css/style.css")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "static content")

    def test_current_password_and_two_new_password_entries_are_required(self):
        self.client.force_login(self.user)

        response = self.client.post(
            "/change-password/",
            {
                "new_password1": "Another-Secure-Password-987!",
                "new_password2": "Another-Secure-Password-987!",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFormError(
            response.context["form"],
            "old_password",
            "This field is required.",
        )

        response = self.client.post(
            "/change-password/",
            {
                "old_password": PASSWORD,
                "new_password1": "Another-Secure-Password-987!",
            },
        )
        self.assertFormError(
            response.context["form"],
            "new_password2",
            "This field is required.",
        )

    def test_current_password_must_be_correct_and_new_passwords_must_match(self):
        self.client.force_login(self.user)

        response = self.client.post(
            "/change-password/",
            {
                "old_password": "wrong-current-password",
                "new_password1": "Another-Secure-Password-987!",
                "new_password2": "Another-Secure-Password-987!",
            },
        )
        self.assertFormError(
            response.context["form"],
            "old_password",
            "Your old password was entered incorrectly. Please enter it again.",
        )

        response = self.client.post(
            "/change-password/",
            {
                "old_password": PASSWORD,
                "new_password1": "Another-Secure-Password-987!",
                "new_password2": "Different-Secure-Password-876!",
            },
        )
        self.assertFormError(
            response.context["form"],
            "new_password2",
            "The two password fields didn’t match.",
        )

    def test_django_password_validators_and_same_password_restriction_apply(self):
        self.client.force_login(self.user)

        invalid_passwords = (
            (PASSWORD, "new_password1"),
            ("123", "new_password2"),
            ("password", "new_password2"),
        )
        for new_password, error_field in invalid_passwords:
            with self.subTest(new_password=new_password):
                response = self.client.post(
                    "/change-password/",
                    {
                        "old_password": PASSWORD,
                        "new_password1": new_password,
                        "new_password2": new_password,
                    },
                )
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].has_error(error_field))
                self.assertTrue(is_logged_in(self.client))

    def test_successful_change_clears_flag_preserves_session_and_grants_access(self):
        self.client.force_login(self.user)
        new_password = "Another-Secure-Password-987!"

        response = self.client.post(
            "/change-password/",
            {
                "old_password": PASSWORD,
                "new_password1": new_password,
                "new_password2": new_password,
            },
        )

        self.assertRedirects(response, "/", fetch_redirect_response=False)
        self.assertTrue(is_logged_in(self.client))
        self.user.refresh_from_db()
        self.assertFalse(self.user.must_change_password)
        self.assertFalse(self.user.check_password(PASSWORD))
        self.assertTrue(self.user.check_password(new_password))
        self.assertContains(self.client.get("/protected/"), "protected content")


class AuthSettingsTests(TestCase):
    def test_real_routes_resolve_to_the_expected_urls(self):
        from django.urls import reverse

        self.assertEqual(reverse("accounts:login"), "/login/")
        self.assertEqual(reverse("accounts:logout"), "/logout/")
        self.assertEqual(reverse("accounts:profile"), "/profile/")
        self.assertEqual(reverse("accounts:password_change"), "/change-password/")

    def test_login_page_is_served_by_the_real_urlconf(self):
        response = self.client.get("/login/")

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/login.html")
