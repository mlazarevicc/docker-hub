"""Run an adapter smoke test against the isolated Harbor instance used by CI."""
import base64
import json
import os
import subprocess
import time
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


if __name__ == "__main__":
    main()
