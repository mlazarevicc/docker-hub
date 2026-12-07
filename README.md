# Docker Hub

A Django implementation of a Docker Hub-like platform.

## Technology

- Python 3.12+
- Django 5.2
- PostgreSQL and Redis for normal runtime and integration tests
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
used by the integration test runner.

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
```

Before applying migrations, configure the custom user model for the application.
Until that model is configured, do not run `python manage.py migrate`.

Start the development server after database setup:

```powershell
python manage.py runserver
```

Open http://127.0.0.1:8000/.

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
a dedicated Redis cache-key prefix. GitHub Actions runs both profiles.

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
- Require a successful Django CI check.
- Require at least one approval.
- Prevent direct pushes.
- On `main`, also prevent force pushes and deletions.