"""Run an adapter smoke test against the isolated Harbor instance used by CI."""
import base64
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

import django
from django.test import override_settings


def main():
    origin = os.environ["HARBOR_SMOKE_URL"]
    address = urlsplit(origin).netloc
    password = os.environ["HARBOR_SMOKE_ADMIN_PASSWORD"]
    admin_auth = base64.b64encode(f"admin:{password}".encode()).decode()

    def api(path, data=None):
        request = Request(
            f"{origin}/api/v2.0{path}",
            data=json.dumps(data).encode() if data is not None else None,
            headers={"Authorization": f"Basic {admin_auth}", "Content-Type": "application/json"},
        )
        with urlopen(request, timeout=5) as response:
            payload = response.read()
            return json.loads(payload) if payload else None

    for attempt in range(45):
        try:
            api("/projects")
            break
        except (URLError, TimeoutError):
            if attempt == 44:
                raise
            time.sleep(2)

    project = "adapter-smoke"
    api("/projects", {"project_name": project, "metadata": {"public": "false"}})
    robot = api("/robots", {
        "name": "metadata", "level": "project", "duration": 1,
        "permissions": [{"kind": "project", "namespace": project, "access": [
            {"resource": "artifact", "action": "list"},
            {"resource": "artifact", "action": "read"},
            {"resource": "tag", "action": "list"},
            {"resource": "tag", "action": "delete"},
        ]}],
    })
    subprocess.run(
        ["docker", "login", address, "-u", "admin", "--password-stdin"],
        input=password + "\n", text=True, check=True, capture_output=True,
    )
    subprocess.run(["docker", "pull", "alpine:3.23"], check=True)
    image = f"{address}/{project}/owner/api"
    for tag in ("v1", "latest"):
        subprocess.run(["docker", "tag", "alpine:3.23", f"{image}:{tag}"], check=True)
        subprocess.run(["docker", "push", "--platform", "linux/amd64", f"{image}:{tag}"], check=True)

    django.setup()
    from accounts.models import User
    from repositories.models import Repository
    from repositories.registry import get_registry_service

    repository = Repository(owner=User(pk=1, username="owner"), name="api")
    with override_settings(
        REGISTRY_API_URL=origin, REGISTRY_API_PROJECT=project,
        REGISTRY_API_USERNAME=robot["name"], REGISTRY_API_PASSWORD=robot["secret"],
    ):
        registry = get_registry_service()
        tags = registry.list_tags(repository)
        assert {tag.name for tag in tags} == {"v1", "latest"}
        assert len({tag.digest for tag in tags}) == 1
        assert all(tag.size and tag.pushed_at for tag in tags)
        registry.delete_tag(repository, "v1")
        assert [tag.name for tag in registry.list_tags(repository)] == ["latest"]

    if len(sys.argv) > 1:
        smoke_test_gateway(api, urlsplit(sys.argv[1]).netloc, sys.argv[2:])


def smoke_test_gateway(api, registry_host, compose):
    project = "portal"
    api("/projects", {"project_name": project, "metadata": {"public": "false"}})
    robot = api("/robots", {
        "name": "transfer", "level": "project", "duration": 1,
        "permissions": [{"kind": "project", "namespace": project, "access": [
            {"resource": "repository", "action": "pull"},
            {"resource": "repository", "action": "push"},
        ]}],
    })
    password = secrets.token_hex(24)
    compose_env = {
        **os.environ,
        "REGISTRY_TRANSFER_USERNAME": robot["name"],
        "REGISTRY_TRANSFER_PASSWORD": robot["secret"],
    }

    def run_compose(*args, **kwargs):
        subprocess.run([*compose, *args], check=True, env=compose_env, **kwargs)

    run_compose("up", "-d", "--build", "--wait", "--wait-timeout", "240", "nginx")
    fixture = f"""
from accounts.models import User
from repositories.models import Repository, Visibility

owner = User.objects.create_user(username="smoke-owner", password={password!r})
User.objects.create_user(username="smoke-other", password={password!r})
Repository.objects.create(owner=owner, name="public")
Repository.objects.create(owner=owner, name="private", visibility=Visibility.PRIVATE)
"""
    run_compose("exec", "-T", "web", "python", "manage.py", "shell", input=fixture, text=True)

    clients = Path(os.environ["DOCKER_CONFIG"]).parent
    for user in ("smoke-owner", "smoke-other", "anonymous"):
        config = clients / user
        config.mkdir()
        # Keep each actor isolated from host credentials and credential helpers.
        (config / "config.json").write_text('{"auths":{"unused.invalid":{}}}', encoding="utf-8")

    def docker(user, *args, password_input=None, denied=False):
        result = subprocess.run(
            ["docker", "--config", str(clients / user), *args],
            input=password_input, text=True, capture_output=True, timeout=120,
        )
        output = result.stdout + result.stderr
        if denied:
            if not result.returncode or not any(
                marker in output.lower() for marker in ("denied", "unauthorized", "401", "403")
            ):
                raise AssertionError(f"Expected registry access denial for {user}: {args}\n{output}")
        else:
            if result.returncode:
                raise RuntimeError(f"Docker command failed for {user}: {args}\n{output}")
        print(f"{user}: {args[0]} {'denied' if denied else 'succeeded'}", flush=True)

    owner = "smoke-owner"
    other = "smoke-other"
    anonymous = "anonymous"
    docker(owner, "login", registry_host, "-u", owner, "--password-stdin",
           password_input="incorrect\n", denied=True)
    for user in (owner, other):
        docker(user, "login", registry_host, "-u", user, "--password-stdin",
               password_input=password + "\n")

    public = f"{registry_host}/{owner}/public:v1"
    private = f"{registry_host}/{owner}/private:v1"
    missing = f"{registry_host}/{owner}/missing:v1"
    # Use fresh tags for denied pushes. Docker can skip uploading an existing manifest.
    public_write = f"{registry_host}/{owner}/public:unauthorized"
    private_write = f"{registry_host}/{owner}/private:unauthorized"
    for image in (public, private, missing, public_write, private_write):
        docker(owner, "tag", "alpine:3.23", image)
    for image in (public, private):
        docker(owner, "push", "--platform", "linux/amd64", image)
        docker(owner, "pull", image)
    docker(anonymous, "pull", public)
    docker(anonymous, "pull", private, denied=True)
    docker(other, "pull", private, denied=True)
    for user, image in (
        (anonymous, public_write),
        (other, public_write),
        (other, private_write),
        (owner, missing),
    ):
        docker(user, "push", "--platform", "linux/amd64", image, denied=True)


if __name__ == "__main__":
    main()
