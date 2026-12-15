import base64
import binascii
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.models import AnonymousUser
from django.db.models import Q
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods


from .models import Repository
from .permissions import RepositoryPermission, get_repository_permission


# The registry can allow 60 seconds of clock skew after exp.
TOKEN_LIFETIME = 240
ACTION_PERMISSIONS = {
    "pull": RepositoryPermission.READ,
    "push": RepositoryPermission.ADMIN,
}


def repository_access(user, scopes):
    requested = {}
    for scope in scopes:
        for item in scope.split():
            fields = item.split(":")
            if len(fields) != 3 or fields[0] != "repository":
                continue
            _, name, actions = fields
            parts = name.split("/")
            if len(parts) not in (1, 2) or not all(parts):
                continue
            supported = set(actions.split(",")) & ACTION_PERMISSIONS.keys()
            if supported:
                requested.setdefault(name, set()).update(supported)

    if not requested:
        return []

    # Match each canonical name in its own namespace.
    lookup = Q()
    for name in requested:
        owner, separator, short_name = name.partition("/")
        if separator:
            lookup |= Q(is_official=False, owner__username=owner, name=short_name)
        else:
            lookup |= Q(is_official=True, name=name)

    access = []
    for repository in Repository.objects.filter(lookup).select_related("owner"):
        name = repository.full_name
        permission = get_repository_permission(user, repository)
        actions = [
            action for action, required in ACTION_PERMISSIONS.items()
            if action in requested.get(name, ()) and permission >= required
        ]
        if actions:
            access.append({"type": "repository", "name": name, "actions": actions})
    return access


def sign_registry_token(subject, now, access):
    key = serialization.load_pem_private_key(
        Path(settings.REGISTRY_TOKEN_KEY_FILE).read_bytes(), password=None
    )
    if not isinstance(key, RSAPrivateKey) or key.key_size < 2048:
        raise ValueError("An RSA signing key of at least 2048 bits is required.")

    public_der = key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    # The registry's certificate trust store indexes public keys by libtrust key ID.
    fingerprint = base64.b32encode(hashlib.sha256(public_der).digest()[:30]).decode()
    key_id = ":".join(fingerprint[i:i + 4] for i in range(0, len(fingerprint), 4))

    issued = int(now.timestamp())
    return jwt.encode(
        {
            "iss": settings.REGISTRY_TOKEN_ISSUER,
            "sub": subject,
            "aud": settings.REGISTRY_TOKEN_SERVICE,
            "iat": issued,
            "nbf": issued,
            "exp": issued + TOKEN_LIFETIME,
            "jti": str(uuid4()),
            "access": access,
        },
        key,
        algorithm="RS256",
        headers={"kid": key_id},
    )


def unauthorized():
    return JsonResponse(
        {"errors": [{"code": "UNAUTHORIZED", "message": "Invalid credentials."}]},
        status=401,
        headers={"WWW-Authenticate": 'Basic realm="Registry"'},
    )


@csrf_exempt
@sensitive_post_parameters("password")
@never_cache
@require_http_methods(["GET", "POST"])
def registry_token(request):
    if not settings.REGISTRY_TOKEN_KEY_FILE:
        return JsonResponse({"error": "Registry token service is disabled."}, status=404)
    if not request.is_secure() and not settings.REGISTRY_TOKEN_ALLOW_LOCAL_HTTP:
        return JsonResponse({"error": "HTTPS required."}, status=403)
    params = request.POST if request.method == "POST" else request.GET
    if params.getlist("service") != [settings.REGISTRY_TOKEN_SERVICE]:
        return JsonResponse({"error": "Invalid registry service."}, status=400)

    user = AnonymousUser()
    authorization = request.headers.get("Authorization")
    if request.method == "POST":
        # Docker Engine can exchange credentials using the OAuth password grant.
        if params.getlist("grant_type") != ["password"]:
            return JsonResponse({"error": "Unsupported grant type."}, status=400)
        usernames = params.getlist("username")
        passwords = params.getlist("password")
        if len(usernames) != 1 or len(passwords) != 1 or not usernames[0] or not passwords[0]:
            return unauthorized()
        user = authenticate(request, username=usernames[0], password=passwords[0])
    elif authorization is not None:
        scheme, _, encoded = authorization.partition(" ")
        if scheme.lower() != "basic" or not encoded:
            return unauthorized()
        try:
            credentials = base64.b64decode(encoded, validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            return unauthorized()
        username, separator, password = credentials.partition(":")
        if not separator or not username or not password:
            return unauthorized()
        user = authenticate(request, username=username, password=password)

    if user is None or (user.is_authenticated and (not user.is_active or user.must_change_password)):
        return unauthorized()

    now = datetime.now(timezone.utc)
    access = repository_access(user, params.getlist("scope"))
    token = sign_registry_token(user.get_username(), now, access)
    return JsonResponse(
        {
            "token": token,
            "access_token": token,
            "scope": " ".join(
                f"repository:{entry['name']}:{','.join(entry['actions'])}" for entry in access
            ),
            "issued_at": now.isoformat(),
            "expires_in": TOKEN_LIFETIME,
        }
    )
