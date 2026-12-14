# Docker Hub

A Django implementation of a Docker Hub-like platform.

## Technology

- Python 3.12+
- Django 5.2
- PostgreSQL, Redis, and Elasticsearch 8.19.0 for the Compose runtime
- Elasticsearch Python client 8.19.0
- SQLite and Django's in-memory cache for fast local tests

## Local setup

Create and activate a virtual environment:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Copy `.env.example` as a reference for the required environment variables. Django
reads the process environment directly; it does not load a `.env` file. Set
`SECRET_KEY` to a newly generated random value, set `DEBUG` to `True` only for
local development, and provide comma-separated hostnames in `ALLOWED_HOSTS`.
Generate a key with:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

Install and start PostgreSQL and Redis locally, create the database named by
`POSTGRES_DB`, and configure their connection variables before starting the
application.

The PostgreSQL variables are:

```text
POSTGRES_DB=dockerhub
POSTGRES_USER=postgres
POSTGRES_PASSWORD=<your-password>
POSTGRES_HOST=127.0.0.1
POSTGRES_PORT=5432
```

The Redis variables are `REDIS_HOST`, `REDIS_PORT`, `REDIS_DB`,
`REDIS_USERNAME`, and `REDIS_PASSWORD`. `REDIS_CACHE_KEY_PREFIX` namespaces
cache keys; `POSTGRES_TEST_DB` optionally overrides the isolated database name
used by the integration test runner. `ELASTICSEARCH_URL` configures the
Elasticsearch HTTP endpoint.

Set environment variables in PowerShell, for example:

```powershell
$env:SECRET_KEY = "replace-with-a-random-secret"
$env:DEBUG = "False"
$env:ALLOWED_HOSTS = "localhost,127.0.0.1"
$env:POSTGRES_DB = "dockerhub"
$env:POSTGRES_USER = "postgres"
$env:POSTGRES_PASSWORD = "your-password"
$env:POSTGRES_HOST = "127.0.0.1"
$env:POSTGRES_PORT = "5432"
$env:REDIS_HOST = "127.0.0.1"
$env:REDIS_PORT = "6379"
$env:REDIS_DB = "0"
$env:ELASTICSEARCH_URL = "http://127.0.0.1:9200"
```

The custom `accounts.User` model is configured. Apply migrations before
manually starting the development server:

```powershell
python manage.py migrate
```

Create the initial super administrator after migrating the database:

```powershell
python manage.py bootstrap_superadmin
```

The generated password is saved to `passwords/superadmin-password.txt` by
default. Set `SUPERADMIN_PASSWORD_FILE` to change this path. The file is created
only when the `superadmin` account is first created and is not logged or
replaced on later runs. Keep the password file private. The account must
change its password after logging in before it can access the rest of the
system.

The super administrator can add administrators from the Administrators page.
The super administrator supplies each account's temporary password; new
administrators must change it at first login before they can access other
system pages.

Start the development server after database setup and migrations:

```powershell
python manage.py runserver
```

Open http://127.0.0.1:8000/.
The root URL displays the home page, and the shared navigation points to the
planned Explore, account, repository, profile, and admin feature paths. When
using Django's development server, set `DEBUG=True` so `runserver` serves the
app's static stylesheet locally.

## Docker image

Build the application image from the repository root:

```powershell
docker build -t docker-hub .
```

The image collects Django static files into `/app/staticfiles` during the build
and starts the application with Gunicorn on port 8000. It does not include
PostgreSQL or Redis; those services and a migrated database must be available
separately.

The public Docker Hub image is `ivanovicmarina/uks-dockerhub:latest`. Pull it
with:

```powershell
docker pull ivanovicmarina/uks-dockerhub:latest
```

Copy the environment example and set a real `SECRET_KEY`, the PostgreSQL
password, and the connection settings for services reachable from the
container:

```powershell
Copy-Item .env.example .env
```

For services running directly on the Docker host, use a hostname reachable from
inside the container (for example, `host.docker.internal` on Docker Desktop)
instead of `127.0.0.1` for `POSTGRES_HOST` and `REDIS_HOST`. The later Compose
setup will use its service names for these hosts. Start the container with the
environment file:

```powershell
docker run --rm --name docker-hub -p 8000:8000 --env-file .env docker-hub
```

The Django settings read configuration from the container's environment. The
environment file is passed to Docker by `--env-file`; the application does not
load `.env` itself. Open http://localhost:8000/.

## Docker Compose

Start the full local stack from the repository root. This Compose setup builds
the web image from the local source:

```powershell
docker compose up --build
```

This starts six containers: the web app, Nginx, PostgreSQL, Redis,
Elasticsearch, and the log shipper.

Open http://localhost/ for the home page. Nginx is the only service published
to the host (port 80); it serves collected static files from `/static/` and
proxies application requests to Django. PostgreSQL, Redis, and Elasticsearch
are available to the app on the private Compose network. Elasticsearch is not
published to the host; the web container uses `ELASTICSEARCH_URL`, defaulting
to `http://elasticsearch:9200`.

Allocate at least 6 GB of RAM to Docker Desktop to run the complete stack.
Elasticsearch is configured as a single node with a 512 MB Java heap and keeps
its data in the persistent `elasticsearch_data` volume. Its security feature
is disabled for this local-only setup; the service is not exposed outside the
private Compose network.

The web container waits for healthy PostgreSQL and Redis, but does not depend
on Elasticsearch to start. It retries the PostgreSQL connection, applies
Django migrations, creates the initial super administrator, refreshes
collected static files, and starts Gunicorn. The log shipper waits for healthy
Elasticsearch and web services. No manual migration or account-creation step
is needed for this stack.

On first startup, Compose generates the super administrator's random password
and writes it to `passwords/superadmin-password.txt` on the host. The host
directory is mounted at `/run/superadmin-password` in the web container; the
container-side file path defaults to
`/run/superadmin-password/superadmin-password.txt`. Override
`SUPERADMIN_PASSWORD_FILE` in `.env` to select a different file path inside
that mounted directory. Ensure the host `passwords/` directory is writable by
the container's `appuser` (UID 10001). To retrieve the credential, read the
host file or run:

```powershell
docker compose exec web cat /run/superadmin-password/superadmin-password.txt
```

The password is written only once. Restarting Compose does not create another
bootstrap account or replace the password file. The file is excluded from Git
and the Docker build context.

On a clean checkout, Compose supplies local-development defaults, including a
development-only `SECRET_KEY` and PostgreSQL password. They are not suitable
for deployment. For other local values, copy `.env.example` to `.env` and
replace its secret placeholders; Compose reads `.env` automatically. Set a
strong `SECRET_KEY` and database/cache credentials in the environment for any
non-local use. Compose uses its own `db` and `redis` service names for the
container-to-container connections.

PostgreSQL and Elasticsearch data are stored in the `postgres_data` and
`elasticsearch_data` named volumes. The shipper's read position is kept in the
`log_shipper_state` volume. These persist across `docker compose down` followed
by `docker compose up`. Do not use `docker compose down --volumes` unless you
intend to delete that data.

Static files are collected into `/app/staticfiles` by the web container and
stored in the shared `staticfiles` named volume. Nginx mounts the same volume
read-only at `/usr/share/nginx/html/static` and serves `/static/` requests
directly. The web container refreshes the volume with `collectstatic` when it
starts.

Verify that Django is using Redis for its cache and can write/read a value:

```powershell
docker compose exec web python manage.py shell -c "from django.conf import settings; from django.core.cache import cache; assert settings.CACHES['default']['BACKEND'] == 'django.core.cache.backends.redis.RedisCache'; cache.set('compose-check', 'ok', 30); assert cache.get('compose-check') == 'ok'; print('Redis cache read/write OK')"
```

Stop the foreground stack with `Ctrl+C`. To remove the containers and network
while keeping the database volume, run:

```powershell
docker compose down
```

## Application logs

Application modules use `logging.getLogger(__name__)`. Django writes events
at INFO level and above to `application.log` in `LOG_DIR`. The default is
`logs/` relative to the project root. Docker Compose stores `/app/logs`
in the `app_logs` volume. The file rotates at 5 MiB and keeps up to three
backups (`application.log.1` through `application.log.3`).

The `log-shipper` Compose service runs
`python manage.py ship_application_logs --interval 30`, checking for new log
lines every 30 seconds. It reads the active file and its rotated backups in
oldest-first order. Incomplete trailing lines are held until a newline arrives.

Logs are indexed into `dockerhub-application-logs`. Its mapping stores
`timestamp` as an Elasticsearch `date`, `level` and `logger` as `keyword`,
`message` as full-text `text`, and the source event ID and filename as
`keyword`. Each document ID is a deterministic hash of the source file identity
and byte offset, so replaying a batch after a restart or network failure does
not create duplicates. The checkpoint in `log_shipper_state` is atomically
advanced only after Elasticsearch acknowledges a batch. Bulk item failures
retry up to three times with exponential delays; if Elasticsearch remains
unavailable, the separate shipper reports the error and retries on its next
30-second cycle without blocking the web app.

To run the Elasticsearch integration test against a real index while the
Compose stack is up:

```powershell
docker compose exec -e ELASTICSEARCH_TEST_URL=http://elasticsearch:9200 log-shipper python manage.py test analytics.tests.ElasticsearchLogShippingIntegrationTests --settings=dockerhub.settings_unit
```

The test creates and removes a uniquely named test index and covers ingestion,
restart deduplication, and retry after a transient failure.

Administrators can search these logs from the **Analytics** page. Anonymous
visitors are sent to login, and non-administrators are denied access. Search
filters include inclusive after/before date-time bounds, an exact log level,
and a word or phrase in the message. Results are ordered by Elasticsearch
relevance, with timestamp as a tie-breaker, and paginated 25 at a time. If
Elasticsearch is unreachable, the page displays a retry message without
affecting the rest of the application. The index name defaults to
`dockerhub-application-logs` and can be changed with `ANALYTICS_LOG_INDEX`.

To run the Analytics search integration test against a real Elasticsearch
index while the Compose stack is up:

```powershell
docker compose exec -e ELASTICSEARCH_TEST_URL=http://elasticsearch:9200 web python manage.py test analytics.tests.ElasticsearchAnalyticsSearchIntegrationTests --settings=dockerhub.settings_unit
```

The test creates and removes a temporary index and verifies date boundaries,
level and phrase filters, relevance ordering, and authorization.

## Analytics logical queries

Administrators can combine log criteria in the **Logical query** field on the
Analytics page. The application translates queries to Elasticsearch and returns
the results in relevance order. Supported criteria are:

```text
level = warning
message contains timeout
message contains "database connection failed"
date before 2026-12-13T10:00:00Z
date after 2026-12-13T10:00:00+01:00
```

Combine criteria with `NOT`, `AND`, `OR`, and parentheses. Operators are
case-insensitive, and precedence is `NOT`, then `AND`, then `OR`. Field names
are case-insensitive; level values are normalized to lowercase. Message
matching words and phrases retains the supplied case and text. Escape a quote
or backslash inside a quoted phrase with `\"` or `\\`.

Date values must be ISO 8601 timestamps with a date and time; seconds and a
timezone are optional. A timestamp without a timezone is interpreted as UTC,
and offset-aware timestamps are converted to UTC in the syntax tree. An empty
or whitespace-only query parses to `None`. Queries are limited to 4096
characters and 32 nested parenthesis levels; syntax errors include a
zero-based position.

For example:

```text
(level = warning OR level = error) AND message contains "error occured"
```

`level` is matched exactly, `message contains` uses phrase matching, and date
comparisons are strict (`before` means earlier than; `after` means later than).
The query can be combined with the Analytics page's date, level, and message
filters; those filters are additionally required to match.

Run the standalone parser suite without Django or Elasticsearch setup:

```powershell
python -m unittest analytics.test_query_parser
```

Run the logical query translation and Analytics view tests with:

```powershell
python manage.py test analytics.tests.LogicalQueryTranslationTests analytics.tests.AnalyticsSearchViewTests
```

Run the end-to-end logical query tests against a real Elasticsearch index while
the Compose stack is up:

```powershell
docker compose exec -e ELASTICSEARCH_TEST_URL=http://elasticsearch:9200 web python manage.py test analytics.tests.ElasticsearchAnalyticsSearchIntegrationTests --settings=dockerhub.settings_unit
```

## Tests

Run the fast suite without PostgreSQL or Redis:

```powershell
$env:UKS_TEST_DB = "ON"
python manage.py test --settings=dockerhub.settings_unit
```

This profile uses an in-memory SQLite database and in-memory cache. For
service-backed integration tests, start PostgreSQL and Redis, configure the
variables above, set `UKS_TEST_DB` to `OFF`, and run:

```powershell
$env:UKS_TEST_DB = "OFF"
python manage.py test --settings=dockerhub.settings_integration
```

The integration profile creates a separate PostgreSQL test database and applies
a dedicated Redis cache-key prefix. Current integration tests use PostgreSQL
and Redis. The Elasticsearch log-shipping integration test is opt-in through
`ELASTICSEARCH_TEST_URL`.

## Continuous integration

[![Django CI on develop](https://github.com/mlazarevicc/docker-hub/actions/workflows/django.yml/badge.svg?branch=develop&event=push)](https://github.com/mlazarevicc/docker-hub/actions/workflows/django.yml)

Django CI runs when a pull request targeting `develop` is opened, reopened,
or updated with new commits. It installs `requirements.txt` on a pinned Python
version, runs the fast test profile, and then runs integration tests with
PostgreSQL and Redis.

Successful runs publish an HTML report for both test profiles under
**coverage-report** from the run's **Artifacts** section. Download it and open `index.html`.
Coverage is reported from the first milestone without a minimum percentage.

## Git workflow

- `main` contains tagged release commits.
- `develop` is the integration branch and must remain testable.
- One feature or bugfix branch is created from `develop` for exactly one GitHub issue.
- Feature branches use `feature-<branch-name>`.
- Bugfix branches use `bugfix-<branch-name>`.

## Milestones and issues

Create at least one milestone for the initial development phase and assign tasks to that milestone before starting implementation. The initial setup issue is included in that milestone.

Suggested labels:

- `setup`
- `feature`
- `bugfix`
- `accounts`
- `repositories`
- `explore`
- `analytics`
- `testing`
- `documentation`
- `priority:high`

## Pull requests

Every pull request must:

1. Reference the issue it completes, for example `Closes #12`.
2. Target `develop` for a feature or bugfix.
3. Pass the Django GitHub Actions workflow.
4. Receive peer review and approval.

After merging, another team member must perform a post-merge peer verification on `develop`, run the test suite, and record the verification in the pull request or issue. A periodic pull request should merge `develop` into `main` and create a release tag.

## Branch protection

Where repository permissions allow, protect `develop` and `main`:

- Require pull requests before merging.
- Require the Django CI `build` status check to pass before merging.
- Require at least one approval.
- Prevent direct pushes.
- On `main`, also prevent force pushes and deletions.