import os
from urllib.parse import unquote, urlsplit

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.test import TestCase


class SettingsConfigurationTests(TestCase):
    def test_home_redirects_to_admin(self):
        response = self.client.get('/')

        self.assertRedirects(response, '/admin/', fetch_redirect_response=False)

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
