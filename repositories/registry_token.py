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
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET


TOKEN_LIFETIME = 300


def sign_registry_token(subject, now):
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
            "access": [],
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


@never_cache
@require_GET
def registry_token(request):
    if not settings.REGISTRY_TOKEN_KEY_FILE:
        return JsonResponse({"error": "Registry token service is disabled."}, status=404)
    if not request.is_secure() and not settings.REGISTRY_TOKEN_ALLOW_LOCAL_HTTP:
        return JsonResponse({"error": "HTTPS required."}, status=403)
    if request.GET.getlist("service") != [settings.REGISTRY_TOKEN_SERVICE]:
        return JsonResponse({"error": "Invalid registry service."}, status=400)

    subject = ""
    authorization = request.headers.get("Authorization")
    if authorization is not None:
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
        if user is None or not user.is_active or user.must_change_password:
            return unauthorized()
        subject = user.get_username()

    # Issue 20 will authorize requested repository scopes. Login grants no actions.
    now = datetime.now(timezone.utc)
    return JsonResponse(
        {
            "token": sign_registry_token(subject, now),
            "issued_at": now.isoformat(),
            "expires_in": TOKEN_LIFETIME,
        }
    )
