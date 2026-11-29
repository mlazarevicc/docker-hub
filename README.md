# Docker Hub

A Django implementation of a Docker Hub-like platform.

## Technology

- Python 3.12+
- Django 5.2
- PostgreSQL for local development
- Docker, Docker Compose, Redis, NGINX, and Elasticsearch will be introduced by later setup issues

## Local setup

Create and activate a virtual environment:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Install and start PostgreSQL locally, then create a database named `dockerhub`.
The default development connection settings are:

```text
POSTGRES_DB=dockerhub
POSTGRES_USER=postgres
POSTGRES_PASSWORD=postgres
POSTGRES_HOST=127.0.0.1
POSTGRES_PORT=5432
```

Override these values in PowerShell when needed:

```powershell
$env:POSTGRES_DB = "dockerhub"
$env:POSTGRES_USER = "postgres"
$env:POSTGRES_PASSWORD = "your-password"
$env:POSTGRES_HOST = "127.0.0.1"
$env:POSTGRES_PORT = "5432"
```

Before applying migrations, configure the custom user model for the application.
Until that model is configured, do not run `python manage.py migrate`.

Start the development server after database setup:

```powershell
python manage.py runserver
```

Open http://127.0.0.1:8000/.

## Tests

Run the complete Django test suite with:

```powershell
python manage.py test
```

Django creates a separate PostgreSQL test database when running the test suite.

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