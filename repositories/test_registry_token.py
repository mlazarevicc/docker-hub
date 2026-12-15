import base64
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import UserRole

from .models import Repository, Visibility
from .registry_token import TOKEN_LIFETIME, sign_registry_token


class RegistryTokenTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(
            username="portal-user", password="portal-test-password"
        )

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        directory = cls.enterClassContext(TemporaryDirectory())
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        path = Path(directory) / "signing-key.pem"
        path.write_bytes(cls.key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ))
        cls.enterClassContext(override_settings(REGISTRY_TOKEN_KEY_FILE=path))

    def request_token(self, password=None, secure=True, username="portal-user", **query):
        url = reverse("registry_token")
        headers = {}
        if password is not None:
            value = base64.b64encode(f"{username}:{password}".encode()).decode()
            headers["Authorization"] = f"Basic {value}"
        return self.client.get(
            url, {"service": "harbor-registry", **query}, secure=secure, headers=headers
        )

    def decode(self, token, **overrides):
        options = {
            "key": self.key.public_key(),
            "algorithms": ["RS256"],
            "audience": "harbor-registry",
            "issuer": "django-registry",
        }
        return jwt.decode(token, **(options | overrides))

    def test_valid_credentials_issue_short_lived_token_without_actions(self):
        response = self.request_token("portal-test-password")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        claims = self.decode(data["token"])
        self.assertEqual(claims["sub"], "portal-user")
        self.assertEqual(claims["access"], [])
        self.assertEqual(claims["exp"] - claims["iat"], TOKEN_LIFETIME)
        self.assertEqual(claims["nbf"], claims["iat"])
        self.assertEqual(data["expires_in"], TOKEN_LIFETIME)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertIn("kid", jwt.get_unverified_header(data["token"]))

    def test_anonymous_token_has_no_actions(self):
        response = self.request_token(scope="repository:owner/api:pull")
        self.assertEqual(response.status_code, 200)
        claims = self.decode(response.json()["token"])
        self.assertEqual(claims["sub"], "")
        self.assertEqual(claims["access"], [])

    def test_wrong_password_and_pending_password_change_are_rejected(self):
        self.assertEqual(self.request_token("wrong-password").status_code, 401)
        self.user.must_change_password = True
        self.user.save(update_fields=["must_change_password"])
        self.assertEqual(self.request_token(
            "portal-test-password", scope="repository:portal-user/api:pull,push"
        ).status_code, 401)

    def test_invalid_service_and_plain_http_are_rejected(self):
        self.assertEqual(self.request_token(service="other").status_code, 400)
        self.assertEqual(self.request_token("portal-test-password", secure=False).status_code, 403)

    def test_registry_claims_and_signature_are_verifiable(self):
        now = datetime.now(timezone.utc)
        token = sign_registry_token("portal-user", now, [])
        other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        for error, overrides in (
            (jwt.InvalidIssuerError, {"issuer": "other"}),
            (jwt.InvalidAudienceError, {"audience": "other"}),
            (jwt.InvalidSignatureError, {"key": other_key.public_key()}),
        ):
            with self.subTest(error=error):
                with self.assertRaises(error):
                    self.decode(token, **overrides)
        expired = sign_registry_token("portal-user", now - timedelta(minutes=10), [])
        with self.assertRaises(jwt.ExpiredSignatureError):
            self.decode(expired)

    def test_scope_permissions_across_roles_and_visibility(self):
        password = "portal-test-password"
        users = get_user_model().objects
        users.create_user(username="reader", password=password)
        users.create_user(username="admin", password=password, role=UserRole.ADMIN)
        users.create_user(username="super-admin", password=password, role=UserRole.SUPER_ADMIN)
        repositories = [
            Repository.objects.create(owner=self.user, name="public-api"),
            Repository.objects.create(owner=self.user, name="private-api", visibility=Visibility.PRIVATE),
            Repository.objects.create(is_official=True, name="official-public"),
            Repository.objects.create(is_official=True, name="official-private", visibility=Visibility.PRIVATE),
        ]
        names = [repository.full_name for repository in repositories]
        read = ["pull"]
        manage = ["pull", "push"]
        cases = {
            None: (read, [], read, []),
            "reader": (read, [], read, []),
            "portal-user": (manage, manage, read, []),
            "admin": (read, [], manage, manage),
            "super-admin": (read, [], manage, manage),
        }
        scopes = [f"repository:{name}:pull,push" for name in names]
        for username, expected in cases.items():
            with self.subTest(username=username):
                response = self.request_token(
                    password if username else None, username=username, scope=scopes
                )
                self.assertEqual(response.status_code, 200)
                claims = self.decode(response.json()["token"])
                self.assertEqual(
                    {entry["name"]: entry["actions"] for entry in claims["access"]},
                    {name: actions for name, actions in zip(names, expected) if actions},
                )
                self.assertTrue(all(entry["type"] == "repository" for entry in claims["access"]))

    def test_multiple_scopes_do_not_grant_unrequested_or_unknown_actions(self):
        Repository.objects.create(owner=self.user, name="api")
        Repository.objects.create(owner=self.user, name="worker")
        response = self.request_token("portal-test-password", scope=[
            "repository:portal-user/api:push,delete repository:portal-user/worker:pull",
            "repository:portal-user/api:push,*",
            "repository:portal-user/missing:pull,push",
            "repository:api:pull",
            "registry:catalog:*",
            "repository:PORTAL-USER/api:pull",
            "malformed",
        ])
        self.assertEqual(response.status_code, 200)
        self.assertCountEqual(self.decode(response.json()["token"])["access"], [
            {"type": "repository", "name": "portal-user/api", "actions": ["push"]},
            {"type": "repository", "name": "portal-user/worker", "actions": ["pull"]},
        ])

    def test_new_token_observes_visibility_change(self):
        repository = Repository.objects.create(owner=self.user, name="api")
        scope = "repository:portal-user/api:pull"
        self.assertTrue(self.decode(self.request_token(scope=scope).json()["token"])["access"])

        repository.visibility = Visibility.PRIVATE
        repository.save(update_fields=["visibility"])

        self.assertEqual(self.decode(self.request_token(scope=scope).json()["token"])["access"], [])

    def test_oauth_password_grant_uses_the_same_permissions(self):
        Repository.objects.create(owner=self.user, name="api", visibility=Visibility.PRIVATE)
        client = self.client_class(enforce_csrf_checks=True)
        credentials = {
            "grant_type": "password",
            "username": "portal-user",
            "password": "portal-test-password",
            "service": "harbor-registry",
            "scope": "repository:portal-user/api:push",
        }
        url = reverse("registry_token")
        response = client.post(url, credentials, secure=True)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["scope"], "repository:portal-user/api:push")
        self.assertEqual(data["token"], data["access_token"])
        self.assertEqual(self.decode(data["token"])["access"][0]["actions"], ["push"])
        self.assertEqual(
            client.post(url, credentials | {"password": "wrong"}, secure=True).status_code, 401
        )
        self.assertEqual(
            client.post(url, credentials | {"grant_type": "refresh_token"}, secure=True).status_code, 400
        )
