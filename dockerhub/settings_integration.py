import os

from django.core.exceptions import ImproperlyConfigured

from .settings import *  # noqa: F403

if UKS_TEST_DB:  # noqa: F405
    raise ImproperlyConfigured(
        'Set UKS_TEST_DB=OFF when using integration test settings.'
    )

if DATABASES['default']['ENGINE'] != 'django.db.backends.postgresql':  # noqa: F405
    raise ImproperlyConfigured('Integration tests require PostgreSQL.')

DATABASES['default']['TEST'] = {  # noqa: F405
    'NAME': os.environ.get('POSTGRES_TEST_DB')
    or f'test_{DATABASES["default"]["NAME"]}',  # noqa: F405
}
CACHES['default']['KEY_PREFIX'] = os.environ.get(  # noqa: F405
    'REDIS_CACHE_KEY_PREFIX',
    'dockerhub-integration',
) or 'dockerhub-integration'
