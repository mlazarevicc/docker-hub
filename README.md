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

Administrators can create public or private official repositories from the
Official Repositories page. Official repositories have unprefixed names, no
owner account, and display the Docker Official Image badge.

The Explore page lists public repositories. Authenticated regular users can
star public repositories they do not own; administrators and anonymous
visitors can browse but cannot star repositories.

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

For the standard stack with Docker CLI access, follow
[Self-hosted Harbor](#self-hosted-harbor). To start the web application and
its supporting services for local development, build from the repository root:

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

## Self-hosted Harbor

Harbor v2.15.5 is pinned for the local integration. Harbor needs at least 2 CPU
cores, 4 GB RAM and 40 GB of disk on a Linux Docker host (8 GB RAM recommended
for Harbor alone). Allocate additional resources for Django, PostgreSQL, Redis
and Elasticsearch if you run the full stack.

1. Download and verify the official **v2.15.5 online installer** from
   https://github.com/goharbor/harbor/releases/tag/v2.15.5. Extract it outside the
   application checkout on the Linux Docker host. Copy `harbor.yml.tmpl` to
   `harbor.yml` and set unique values for `harbor_admin_password` and the
   internal database password. Set `data_volume` to a dedicated persistent
   directory. Keep the installer's internal database and cache enabled. For
   the isolated local proof use `hostname: harbor-poc.test`,
   `external_url: http://127.0.0.1:5080` and `http.port: 5080`. Remove the
   `https` block. For the internal stack, configure the private Harbor proxy
   origin rather than the test loopback URL. Keep the configuration and generated secrets
   outside version control.
2. Run `sudo ./prepare` from the Harbor installer directory. Use the generated
   configuration with the commands below. The installer-generated Compose file
   publishes ports on its own, so use it as input to the converter.
Run the authenticated Compose configuration below from the repository root,
with `HARBOR_HOME` set to the absolute installer directory. The application and
Harbor run in one Compose project. The Harbor proxy and registry stay internal.
Image data persists in `harbor_registry_data`, and Harbor stores its database
and signing keys in the installer data directory.

### Standard Compose startup with the authenticated registry

Generate the token signing files on the Docker host with OpenSSL. Use a new
directory outside the checkout. The private PEM must be readable by the
Django container user (UID 10001 on Linux) and kept private. Harbor receives
only the public certificate.

```bash
KEYS="$HOME/dockerhub-registry-keys"
sh scripts/generate_registry_keys.sh "$KEYS"
sudo chown 10001 "$KEYS/signing-key.pem"
```

For the standard startup, prepare Harbor and its project accounts, then generate
the Compose fragment with a public HTTPS origin and an appropriate TLS
certificate and private key. The TLS files are separate from the JWT signing
files. Add the registry hostname to `ALLOWED_HOSTS`.

```bash
python3 scripts/harbor_compose.py "$HARBOR_HOME" \
  --token-origin https://registry.example.com --token-keys "$KEYS" \
  --tls-cert /path/to/fullchain.pem --tls-key /path/to/tls-key.pem \
  > "$HARBOR_HOME/portal.compose.json"
docker compose -f docker-compose.yml -f "$HARBOR_HOME/portal.compose.json" up -d --build
docker login registry.example.com -u YOUR_PORTAL_USERNAME
```

For an isolated local test, use `--token-origin http://127.0.0.1:5081` and omit
the TLS arguments. The generated gateway binds that port to loopback only.
With the Harbor project and robot accounts configured below, run the same
combined Compose command. Create a repository in the portal, then substitute
its owner and name below. Use the configured HTTPS host in place of
`127.0.0.1:5081` outside local development.

```bash
registry=127.0.0.1:5081
image="$registry/owner/name:v1"
docker login "$registry" -u YOUR_PORTAL_USERNAME
docker pull alpine:3.23
docker tag alpine:3.23 "$image"
docker push "$image"
docker pull "$image"
```

For a public repository, run `docker logout "$registry"` and then
`docker pull "$image"` to verify anonymous access. A private image requires
an authorized portal account. The ordinary application HTTP listener does not serve
the token endpoint. Keep the loopback configuration out of releases.

The gateway routes image operations through Harbor Core and token requests to
Django. Docker CLI uses \`owner/name\` for personal repositories and \`name\`
for official repositories, after the repository is created in the portal.
Public pulls are available anonymously. Private pulls and all pushes require
management permission for the repository. An incorrect password or a pending
mandatory password change is rejected.

Registry tokens expire after four minutes. The registry can allow up to one
extra minute for clock skew. After a visibility or permission change, new
tokens reflect current permissions immediately and previously issued tokens
can authorize new requests for up to five minutes from issuance. This does
not interrupt transfers already authorized or remove images already pulled.

### Harbor project and service accounts

Create a private Harbor project for the portal. Pass its name to the Compose
generator with `--registry-project` (default `portal`). Docker clients keep
using `owner/name` or the unprefixed official name. The gateway forwards them
as `project/owner/name` and `project/name` through Harbor Core so pushes
populate Harbor's artifact index.

Create two project robot accounts. Give the transfer account Pull Repository
and Push Repository permissions. Give the metadata account List Artifact,
Read Artifact, List Tag and Delete Tag permissions. Set these variables in
the private Compose environment file. Quote robot usernames with single
quotes when they contain a dollar sign.

```dotenv
REGISTRY_API_USERNAME='replace-with-metadata-robot-name'
REGISTRY_API_PASSWORD='replace-with-metadata-robot-secret'
REGISTRY_TRANSFER_USERNAME='replace-with-transfer-robot-name'
REGISTRY_TRANSFER_PASSWORD='replace-with-transfer-robot-secret'
```

Regenerate the private portal Compose fragment and restart from the combined
configuration. After pushing a tag, refresh the local metadata with
`docker compose -f docker-compose.yml -f "$HARBOR_HOME/portal.compose.json" exec web python manage.py refresh_registry_tags owner/name`.
For an official repository pass its unprefixed name to the command. A tag
pushed before this mapping needs to be pushed again through the updated
gateway to appear in the Harbor project and the PostgreSQL mirror.

### Registry integration smoke test

From the repository root on Linux or WSL with Docker Compose, Python
dependencies installed, and `sudo` available, run:

```bash
bash scripts/test_harbor_adapter.sh
```

CI runs the same test. It starts a fresh Compose project, checks metadata
against Harbor, and exercises login, push, pull and access denials through the
portal's Nginx endpoint. The test uses loopback ports 5080 and 5081 and removes
its Compose volumes on exit.

### Isolated compatibility check

On a disposable Linux Docker host, create a third Compose fragment **outside
the repository** with the following settings. This temporarily exposes only
Harbor's own Nginx proxy on the test host's loopback address.

```yaml
services:
  proxy:
    networks:
      poc: {}
    ports:
      - "127.0.0.1:5080:8080"
networks:
  poc: {}
```

Start only the Harbor services in a dedicated Compose project. Use a fresh
installer data directory for the test and pass the third fragment last.

```bash
poc=(docker compose -p harbor-poc -f docker-compose.yml
     -f "$HARBOR_HOME/internal.compose.json" -f "$HARBOR_HOME/poc.compose.yml")
"${poc[@]}" up -d proxy registryctl jobservice
```

Sign in to Harbor locally and create a **private** project named `poc`. Verify
that an unauthenticated request to `http://127.0.0.1:5080/v2/` receives a
`401` challenge. Then sign in to the registry
using `docker login 127.0.0.1:5080 -u admin` (enter the password at the prompt).
Use these commands with a disposable image.

```bash
image=127.0.0.1:5080/poc/smoke
docker pull alpine:3.23
docker tag alpine:3.23 "$image:v1"
docker tag alpine:3.23 "$image:latest"
docker push "$image:v1"
docker push "$image:latest"
docker pull "$image:v1"
docker pull "$image:latest"
```

List artifacts and tags and confirm that both tag names belong to the **same**
digest. Set `digest` to that digest before running the DELETE command. Curl
prompts for the Harbor password.

```bash
api=http://127.0.0.1:5080/api/v2.0/projects/poc/repositories/smoke/artifacts
curl --fail-with-body -u admin "$api?with_tag=true"
curl --fail-with-body -u admin -X DELETE "$api/$digest/tags/v1"
curl --fail-with-body -u admin "$api?with_tag=true"
```

Check that the final list contains `latest` with the original digest and omits
`v1`. From a fresh client image cache, confirm that
`docker pull "$image:latest"` succeeds and `docker pull "$image:v1"` fails with
a missing manifest. Run `"${poc[@]}" down` and then start the same services
again with `"${poc[@]}" up -d proxy registryctl jobservice`. Confirm that
`latest` still pulls. Stop the isolated project with `"${poc[@]}" down`.
Keep the loopback fragment out of release configuration.

Verified locally with Harbor v2.15.5 and Docker Desktop's Linux engine
(Docker Engine 29.1.3, 8 vCPUs and about 7.6 GiB RAM allocated). The private
project accepted authenticated push and pull. The API listed `v1` and
`latest` on the same digest. After deleting `v1`, its pull failed and
`latest` still pulled at the original digest, including after a Compose
down/up. The combined configuration without the test fragment publishes
only the application's Nginx port.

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