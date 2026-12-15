import base64
import json
import secrets
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, build_opener

import jwt
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.cache import never_cache

from .harbor_registry import NoRedirects


@never_cache
def authorize_registry_request(request):
    secret = settings.REGISTRY_GATEWAY_SECRET
    supplied = request.headers.get("X-Registry-Gateway-Secret", "")
    if not secret or not secrets.compare_digest(secret, supplied):
        return HttpResponse(status=404)

    name = request.headers.get("X-Registry-Repository", "")
    method = request.headers.get("X-Registry-Method", "")
    action = "pull" if method in ("GET", "HEAD") else "push"
    if method not in ("GET", "HEAD", "POST", "PATCH", "PUT"):
        return HttpResponse(status=403)

    challenge = (
        f'Bearer realm="{settings.REGISTRY_TOKEN_ORIGIN}/registry/token",'
        f'service="{settings.REGISTRY_TOKEN_SERVICE}"'
    )
    if name:
        actions = "pull,push" if action == "push" else "pull"
        challenge += f',scope="repository:{name}:{actions}"'
    denied = HttpResponse(status=401, headers={"WWW-Authenticate": challenge})

    scheme, _, encoded = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not encoded:
        return denied

    key = load_pem_private_key(Path(settings.REGISTRY_TOKEN_KEY_FILE).read_bytes(), password=None)
    try:
        claims = jwt.decode(
            encoded, key.public_key(), algorithms=["RS256"],
            issuer=settings.REGISTRY_TOKEN_ISSUER, audience=settings.REGISTRY_TOKEN_SERVICE,
            options={"require": ["exp", "iat", "nbf", "access"]},
        )
    except jwt.PyJWTError:
        return denied

    if not name:
        return HttpResponse(
            "{}", content_type="application/json",
            headers={"Docker-Distribution-Api-Version": "registry/2.0"},
        )
    if not any(
        entry["type"] == "repository" and entry["name"] == name and action in entry["actions"]
        for entry in claims["access"]
    ):
        return denied

    username = settings.REGISTRY_TRANSFER_USERNAME
    password = settings.REGISTRY_TRANSFER_PASSWORD
    if not username or not password:
        return HttpResponse(status=503)

    credentials = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
    params = urlencode({
        "service": "harbor-registry",
        "scope": f"repository:{settings.REGISTRY_API_PROJECT}/{name}:{actions}",
    })
    upstream = Request(
        f"{settings.REGISTRY_HARBOR_CORE_URL}/service/token?{params}",
        headers={"Authorization": f"Basic {credentials}"},
    )
    try:
        with build_opener(NoRedirects()).open(upstream, timeout=5) as response:
            harbor_token = json.load(response)["token"]
        if not isinstance(harbor_token, str) or not harbor_token:
            return HttpResponse(status=502)
    except (OSError, ValueError, KeyError, TypeError):
        return HttpResponse(status=502)
    return HttpResponse(status=204, headers={"X-Harbor-Authorization": f"Bearer {harbor_token}"})
