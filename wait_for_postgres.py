import os
import sys
import time

import django
import psycopg
from django.conf import settings

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'dockerhub.settings')
django.setup()

database = settings.DATABASES['default']

for attempt in range(60):
    try:
        with psycopg.connect(
            dbname=database['NAME'],
            user=database['USER'],
            password=database['PASSWORD'],
            host=database['HOST'],
            port=database['PORT'],
            connect_timeout=3,
        ):
            print('PostgreSQL is ready.', flush=True)
            break
    except psycopg.OperationalError as error:
        if attempt == 59:
            print(f'PostgreSQL did not become ready: {error}', file=sys.stderr)
            raise SystemExit(1)
        print('Waiting for PostgreSQL...', flush=True)
        time.sleep(2)
