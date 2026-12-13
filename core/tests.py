import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID
from urllib.parse import unquote, urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.staticfiles import finders
from django.core.exceptions import PermissionDenied
from django.core.cache import cache
from django.db import connection
from django.templatetags.static import static
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import get_resolver

from accounts.models import User, UserRole

from .views import home, page_not_found, permission_denied, server_error


class SettingsConfigurationTests(TestCase):
    def test_home_page_is_the_root_route(self):
        response = self.client.get('/')

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'home.html')
        self.assertContains(response, 'href="/explore/"')

    def test_security_settings_read_from_environment(self):
        if os.environ.get('SECRET_KEY'):
            self.assertEqual(settings.SECRET_KEY, os.environ['SECRET_KEY'])

        self.assertEqual(
            settings.DEBUG,
            os.environ.get('DEBUG', '').strip().lower()
            in {'1', 'true', 'yes', 'on'},
        )
        configured_hosts = {
            host.strip()
            for host in os.environ.get('ALLOWED_HOSTS', '').split(',')
            if host.strip()
        }
        self.assertTrue(configured_hosts.issubset(settings.ALLOWED_HOSTS))
        self.assertLessEqual(
            set(settings.ALLOWED_HOSTS) - configured_hosts,
            {'testserver'},
        )

    def test_test_database_and_cache_match_selected_profile(self):
        if settings.UKS_TEST_DB:
            self.assertEqual(
                settings.DATABASES['default']['ENGINE'],
                'django.db.backends.sqlite3',
            )
            database_name = settings.DATABASES['default']['NAME']
            self.assertTrue(
                database_name == ':memory:' or 'mode=memory' in database_name
            )
            self.assertEqual(
                settings.CACHES['default']['BACKEND'],
                'django.core.cache.backends.locmem.LocMemCache',
            )
        else:
            self.assertEqual(
                settings.DATABASES['default']['ENGINE'],
                'django.db.backends.postgresql',
            )
            self.assertEqual(
                settings.CACHES['default']['BACKEND'],
                'django.core.cache.backends.redis.RedisCache',
            )
            self.assertEqual(
                settings.DATABASES['default']['TEST']['NAME'],
                os.environ.get('POSTGRES_TEST_DB')
                or f'test_{os.environ.get("POSTGRES_DB", "dockerhub")}',
            )
            self.assertEqual(
                settings.CACHES['default']['KEY_PREFIX'],
                os.environ.get('REDIS_CACHE_KEY_PREFIX')
                or 'dockerhub-integration',
            )

    def test_service_connections_use_environment_values(self):
        if settings.UKS_TEST_DB:
            self.skipTest('The unit profile does not use external services.')

        database = settings.DATABASES['default']
        self.assertEqual(
            database['USER'], os.environ.get('POSTGRES_USER', 'postgres')
        )
        self.assertEqual(
            database['PASSWORD'], os.environ.get('POSTGRES_PASSWORD', '')
        )
        self.assertEqual(
            database['HOST'], os.environ.get('POSTGRES_HOST', '127.0.0.1')
        )
        self.assertEqual(
            database['PORT'], os.environ.get('POSTGRES_PORT', '5432')
        )

        redis = urlsplit(settings.CACHES['default']['LOCATION'])
        self.assertEqual(
            redis.hostname, os.environ.get('REDIS_HOST', '127.0.0.1')
        )
        self.assertEqual(
            redis.port, int(os.environ.get('REDIS_PORT', '6379'))
        )
        self.assertEqual(
            redis.path.lstrip('/'), os.environ.get('REDIS_DB', '0')
        )
        self.assertEqual(
            unquote(redis.username or ''),
            os.environ.get('REDIS_USERNAME', ''),
        )
        self.assertEqual(
            unquote(redis.password or ''),
            os.environ.get('REDIS_PASSWORD', ''),
        )

    def test_service_database_uses_isolated_test_database(self):
        if settings.UKS_TEST_DB:
            self.skipTest('The unit profile does not use external services.')

        with connection.cursor() as cursor:
            cursor.execute('SELECT current_database()')
            database_name = cursor.fetchone()[0]

        self.assertEqual(
            database_name,
            settings.DATABASES['default']['TEST']['NAME'],
        )

    def test_configured_cache_can_store_and_retrieve_values(self):
        cache.set('settings-configuration-test', 'ready', timeout=5)

        self.assertEqual(cache.get('settings-configuration-test'), 'ready')


class CorePageTests(TestCase):
    def assertLogoutForm(self, response):
        # Logout changes state, so it is a CSRF-protected POST form, not a link.
        self.assertContains(
            response, '<form class="nav-form" method="post" action="/logout/">'
        )
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assertContains(response, '>Logout</button>')
        self.assertNotContains(response, 'href="/logout/"')

    def assertLogoutIsLast(self, response):
        html = response.content.decode()
        logout_position = html.index('>Logout</button>')
        navigation_end = html.index('</ul>', logout_position)
        self.assertNotIn('<li>', html[logout_position:navigation_end])

    def test_anonymous_navigation(self):
        response = self.client.get('/')

        for label, href in (
            ('Explore', '/explore/'),
            ('Login', '/login/'),
            ('Register', '/register/'),
        ):
            with self.subTest(label=label):
                self.assertContains(response, f'href="{href}">{label}</a>')
        self.assertNotContains(response, 'action="/logout/"')
        self.assertNotContains(response, 'User Management')

    def test_regular_user_navigation(self):
        user = User.objects.create_user(
            username='regular-user', password='example-password'
        )
        self.client.force_login(user)

        response = self.client.get('/')

        for label, href in (
            ('Explore', '/explore/'),
            ('Repositories', '/repositories/'),
            ('Profile', '/profile/'),
        ):
            with self.subTest(label=label):
                self.assertContains(response, f'href="{href}">{label}</a>')
        self.assertLogoutForm(response)
        self.assertLogoutIsLast(response)
        self.assertNotContains(response, 'href="/login/"')
        self.assertNotContains(response, 'Official Repositories')
        self.assertNotContains(response, 'href="/administrators/"')
        self.assertNotContains(response, 'href="/users/"')

    def test_admin_navigation(self):
        user = User.objects.create_user(
            username='admin-user',
            password='example-password',
            role=UserRole.ADMIN,
        )
        superadmin = User.objects.create_superuser(
            username='superadmin',
            password='example-password',
            role=UserRole.SUPER_ADMIN,
        )
        for admin_user in (user, superadmin):
            with self.subTest(role=admin_user.role):
                self.client.force_login(admin_user)
                response = self.client.get('/')

                for label, href in (
                    ('Explore', '/explore/'),
                    ('Repositories', '/repositories/'),
                    ('Profile', '/profile/'),
                    ('Users', '/users/'),
                    ('Official Repositories', '/official-repositories/'),
                    ('Analytics', '/analytics/'),
                ):
                    with self.subTest(label=label):
                        self.assertContains(response, f'href="{href}">{label}</a>')
                if admin_user.is_superadmin_role:
                    self.assertContains(response, 'href="/administrators/"')
                else:
                    self.assertNotContains(response, 'href="/administrators/"')
                self.assertNotContains(response, 'User Management')
                self.assertLogoutForm(response)
                self.assertLogoutIsLast(response)

    def test_messages_are_rendered_with_consistent_styles(self):
        request = RequestFactory().get('/')
        request.session = {}
        request._messages = FallbackStorage(request)
        messages.success(request, 'Changes saved.')

        response = home(request)

        self.assertContains(response, 'class="message message-success"')
        self.assertContains(response, 'Changes saved.')

    @override_settings(DEBUG=False)
    def test_custom_404_page_is_used(self):
        response = self.client.get('/missing-page/')

        self.assertEqual(response.status_code, 404)
        self.assertTemplateUsed(response, '404.html')
        self.assertContains(response, 'Page not found', status_code=404)

    @override_settings(DEBUG=False)
    def test_custom_403_and_500_pages(self):
        request = RequestFactory().get('/')
        cases = (
            (permission_denied(request, PermissionDenied()), 403, 'Access denied'),
            (server_error(request), 500, 'Something went wrong'),
        )

        for response, status_code, text in cases:
            with self.subTest(status_code=status_code):
                self.assertEqual(response.status_code, status_code)
                self.assertContains(response, text, status_code=status_code)

    def test_custom_error_handlers_are_registered(self):
        resolver = get_resolver()

        self.assertIs(resolver.resolve_error_handler(403), permission_denied)
        self.assertIs(resolver.resolve_error_handler(404), page_not_found)
        self.assertIs(resolver.resolve_error_handler(500), server_error)

    def test_stylesheet_is_discoverable_and_uses_absolute_static_url(self):
        self.assertEqual(settings.STATIC_URL, '/static/')
        self.assertIsNotNone(finders.find('core/css/style.css'))
        self.assertEqual(static('core/css/style.css'), '/static/core/css/style.css')


class ApplicationLoggingTests(SimpleTestCase):
    def run_with_logging(self, code, directory):
        result = subprocess.run(
            [sys.executable, "-c", "import django; django.setup()\n" + code],
            cwd=settings.BASE_DIR,
            env={
                **os.environ,
                "DJANGO_SETTINGS_MODULE": "dockerhub.settings_unit",
                "LOG_DIR": str(directory),
            },
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_application_events_are_written_as_json_lines(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary) / "application-logs"
            self.run_with_logging(
                r"""
import logging

logging.getLogger("accounts.views").info("Account created")
logging.getLogger("repositories.views").warning("Repository action rejected")
logging.getLogger("analytics.views").error("Log import failed: %s", "example\nerror")
logging.getLogger("core.views").debug("Ignored")
""",
                directory,
            )
            lines = (directory / "application.log").read_text(encoding="utf-8").splitlines()

        records = [json.loads(line) for line in lines]
        self.assertEqual(
            [(entry["level"], entry["logger"], entry["message"]) for entry in records],
            [
                ("INFO", "accounts.views", "Account created"),
                ("WARNING", "repositories.views", "Repository action rejected"),
                ("ERROR", "analytics.views", "Log import failed: example\nerror"),
            ],
        )
        for entry in records:
            self.assertEqual(set(entry), {"id", "timestamp", "level", "logger", "message"})
            self.assertEqual(UUID(entry["id"]).version, 4)
            self.assertEqual(datetime.fromisoformat(entry["timestamp"]).utcoffset(), timedelta(0))
        self.assertEqual(len({entry["id"] for entry in records}), len(records))

    def test_application_log_rotates_and_keeps_three_backups(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self.run_with_logging(
                """
import logging

logger = logging.getLogger("core")
handler = logger.handlers[0]
assert handler.maxBytes == 5 * 1024 * 1024
handler.maxBytes = 256
for index in range(6):
    logger.info("event-%d %s", index, "x" * 100)
""",
                directory,
            )
            files = sorted(directory.iterdir())
            self.assertEqual(
                [file.name for file in files],
                ["application.log", "application.log.1", "application.log.2", "application.log.3"],
            )
            for file, index in zip(files, (5, 4, 3, 2)):
                entry = json.loads(file.read_text(encoding="utf-8"))
                self.assertTrue(entry["message"].startswith(f"event-{index} "))
