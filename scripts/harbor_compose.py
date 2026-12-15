import argparse
import json
import re
import subprocess
import sys
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlsplit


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


def file_mount(source, target):
    if not source.is_file():
        raise ValueError(f"Missing configuration file: {source}")
    return {"type": "bind", "source": str(source), "target": target, "read_only": True,
            "bind": {"create_host_path": False}}


def configure_token_gateway(compose, origin, keys, tls_cert, tls_key):
    parsed = urlsplit(origin)
    if (
        parsed.scheme not in ("https", "http")
        or not re.fullmatch(r"[a-zA-Z0-9.-]+(?::[0-9]+)?", parsed.netloc)
        or parsed.path or parsed.query or parsed.fragment
        or not parsed.hostname
    ):
        raise ValueError("Provide a registry origin such as https://registry.example.com.")
    local_http = parsed.scheme == "http"
    if local_http and (parsed.hostname != "127.0.0.1" or not parsed.port):
        raise ValueError("HTTP is allowed only on an explicit 127.0.0.1 test port.")
    if not local_http and (tls_cert is None or tls_key is None):
        raise ValueError("HTTPS requires --tls-cert and --tls-key.")
    if local_http and (tls_cert is not None or tls_key is not None):
        raise ValueError("TLS files require an HTTPS registry origin.")

    web_key = "/run/registry-token/signing-key.pem"
    registry_cert = "/run/registry-token/signing-cert.pem"
    key_mount = file_mount(keys / "signing-key.pem", web_key)
    cert_mount = file_mount(keys / "signing-cert.pem", registry_cert)
    gateway_port = 8081 if local_http else 8443
    published_port = parsed.port or 443

    # Harbor Core still uses its internal Basic-auth registry for management.
    # The gateway uses a second listener backed by the same Harbor storage.
    registry = deepcopy(compose["services"]["registry"])
    registry.setdefault("environment", {}).update(
        REGISTRY_AUTH=json.dumps({
            "token": {
                "realm": f"{origin}/registry/token",
                "issuer": "django-registry",
                "service": "harbor-registry",
                "rootcertbundle": registry_cert,
            },
        }),
        REGISTRY_STORAGE_MAINTENANCE=json.dumps({"uploadpurging": {"enabled": False}}),
    )
    registry["volumes"].append(cert_mount)
    registry["depends_on"]["harbor-redis"] = {"condition": "service_started"}
    compose["services"]["portal-registry"] = registry
    tls = ""
    nginx_mounts = []
    if not local_http:
        nginx_mounts.extend((
            file_mount(tls_cert.resolve(), "/run/registry-tls/cert.pem"),
            file_mount(tls_key.resolve(), "/run/registry-tls/key.pem"),
        ))
        tls = """
    ssl_certificate /run/registry-tls/cert.pem;
    ssl_certificate_key /run/registry-tls/key.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
"""
    nginx_config = keys / "portal-registry.conf"
    nginx_config.write_text(f"""server {{
    listen {gateway_port}{' ssl' if tls else ''};
    server_name _;
    {tls}
    location = /registry/token {{
        access_log off;
        proxy_pass http://web:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Cookie "";
    }}

    location /v2/ {{
        client_max_body_size 0;
        proxy_http_version 1.1;
        proxy_request_buffering off;
        proxy_pass http://portal-registry:5000;
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-Proto $scheme;
    }}

    location / {{
        return 404;
    }}
}}
""", encoding="utf-8")
    nginx_mounts.append(file_mount(nginx_config, "/etc/nginx/conf.d/portal-registry.conf"))
    compose["services"]["nginx"] = {
        "depends_on": {"portal-registry": {"condition": "service_started"}},
        "networks": ["default", "harbor"],
        "ports": [{"target": gateway_port, "published": str(published_port),
                   **({"host_ip": "127.0.0.1"} if local_http else {})}],
        "volumes": nginx_mounts,
    }
    compose["services"]["web"] = {
        "environment": {
            "REGISTRY_TOKEN_KEY_FILE": web_key,
            "REGISTRY_TOKEN_ALLOW_LOCAL_HTTP": "true" if local_http else "false",
        },
        "volumes": [key_mount],
    }


def main():
    parser = argparse.ArgumentParser(
        description="Generate a private Harbor Compose fragment from the official installer."
    )
    parser.add_argument("installer_dir", type=Path)
    parser.add_argument("--token-origin")
    parser.add_argument("--token-keys", type=Path)
    parser.add_argument("--tls-cert", type=Path)
    parser.add_argument("--tls-key", type=Path)
    args = parser.parse_args()
    if bool(args.token_origin) != bool(args.token_keys):
        parser.error("--token-origin and --token-keys must be supplied together")
    if not args.token_origin and (args.tls_cert or args.tls_key):
        parser.error("TLS files require --token-origin")

    source = args.installer_dir.resolve() / "docker-compose.yml"
    result = subprocess.run(
        ["docker", "compose", "-f", str(source), "config", "--no-env-resolution", "--format", "json"],
        check=True,
        stdout=subprocess.PIPE,
        encoding="utf-8",
    )
    compose = internal_harbor(json.loads(result.stdout))
    if args.token_origin:
        try:
            configure_token_gateway(
                compose, args.token_origin, args.token_keys.resolve(), args.tls_cert, args.tls_key
            )
        except ValueError as error:
            parser.error(str(error))
    # Compose interpolates strings when it reads this fragment a second time.
    sys.stdout.write(json.dumps(compose, indent=2).replace("$", "$$") + "\n")


if __name__ == "__main__":
    main()
