import argparse
import json
import subprocess
import sys
from pathlib import Path


HARBOR_VERSION = "v2.15.5"


def internal_harbor(compose):
    services = compose["services"]
    for name, component in (
        ("core", "harbor-core"),
        ("proxy", "nginx-photon"),
        ("registryctl", "harbor-registryctl"),
        ("postgresql", "harbor-db"),
    ):
        if services[name]["image"] != f"goharbor/{component}:{HARBOR_VERSION}":
            raise ValueError(f"Prepare Harbor {HARBOR_VERSION} before generating this configuration.")

    # Harbor's Redis DNS name is needed inside its own network only.
    services["harbor-redis"] = services.pop("redis")
    services["harbor-redis"]["networks"]["harbor"] = {"aliases": ["redis"]}

    # Use Docker's local logs so even Harbor's syslog listener stays unpublished.
    del services["log"]
    for service in services.values():
        service.pop("container_name", None)
        service.pop("ports", None)
        service.pop("logging", None)
        dependencies = service.get("depends_on", {})
        dependencies.pop("log", None)
        if "redis" in dependencies:
            dependencies["harbor-redis"] = dependencies.pop("redis")

    harbor_network = compose["networks"]["harbor"]
    harbor_network.pop("name", None)
    harbor_network["internal"] = True

    # Retain the installer's mounts for secrets and database state.
    for name in ("registry", "registryctl"):
        volumes = services[name]["volumes"]
        storage = next(volume for volume in volumes if volume["target"] == "/storage")
        storage.clear()
        storage.update(type="volume", source="harbor_registry_data", target="/storage")
        services[name].setdefault("depends_on", {})["harbor-storage-init"] = {
            "condition": "service_completed_successfully",
        }

    # Docker creates the named volume owned by root. Harbor runs as harbor.
    services["harbor-storage-init"] = {
        "image": services["registry"]["image"],
        "user": "0:0",
        "network_mode": "none",
        "entrypoint": ["chown"],
        "command": ["harbor:harbor", "/storage"],
        "cap_drop": ["ALL"],
        "cap_add": ["CHOWN"],
        "healthcheck": {"disable": True},
        "volumes": ["harbor_registry_data:/storage"],
    }

    return {
        "services": services,
        "networks": {"harbor": harbor_network},
        "volumes": {"harbor_registry_data": {}},
    }


def main():
    parser = argparse.ArgumentParser(
        description="Generate a private Harbor Compose fragment from the official installer."
    )
    parser.add_argument("installer_dir", type=Path)
    args = parser.parse_args()

    source = args.installer_dir.resolve() / "docker-compose.yml"
    result = subprocess.run(
        ["docker", "compose", "-f", str(source), "config", "--no-env-resolution", "--format", "json"],
        check=True,
        stdout=subprocess.PIPE,
        encoding="utf-8",
    )
    compose = internal_harbor(json.loads(result.stdout))
    # Compose interpolates strings when it reads this fragment a second time.
    sys.stdout.write(json.dumps(compose, indent=2).replace("$", "$$") + "\n")


if __name__ == "__main__":
    main()
