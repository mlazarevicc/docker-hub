from datetime import datetime, timezone
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from .registry_token import sign_registry_token


@override_settings(
    REGISTRY_API_PROJECT="portal",
    REGISTRY_GATEWAY_SECRET="internal-test-secret",
    REGISTRY_TOKEN_ORIGIN="https://registry.example.test",
    REGISTRY_TRANSFER_USERNAME="robot-transfer",
    REGISTRY_TRANSFER_PASSWORD="robot-password",
)
class RegistryBridgeTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        path = Path(cls.enterClassContext(TemporaryDirectory())) / "key.pem"
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        path.write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ))
        cls.enterClassContext(override_settings(REGISTRY_TOKEN_KEY_FILE=path))

    def request(self, token=None, method="GET", name="alice/api", secret="internal-test-secret"):
        return self.client.get("/registry/authorize", headers={
            "X-Registry-Gateway-Secret": secret,
            "X-Registry-Repository": name,
            "X-Registry-Method": method,
            "Authorization": f"Bearer {token}" if token else "",
        })

    def token(self, actions):
        return sign_registry_token("alice", datetime.now(timezone.utc), [
            {"type": "repository", "name": "alice/api", "actions": actions},
        ])

    def test_direct_requests_cannot_exchange_a_token(self):
        with patch("repositories.registry_bridge.build_opener") as opener:
            self.assertEqual(self.request(self.token(["pull"]), secret="").status_code, 404)
        opener.assert_not_called()

    def test_pull_token_cannot_authorize_push_or_a_different_repository(self):
        token = self.token(["pull"])
        with patch("repositories.registry_bridge.build_opener") as opener:
            self.assertEqual(self.request(token, method="PUT").status_code, 401)
            self.assertEqual(self.request(token, name="bob/api").status_code, 401)
        opener.assert_not_called()

    def test_pull_token_exchanges_only_for_the_mapped_repository(self):
        from io import BytesIO
        from urllib.parse import parse_qs, urlsplit

        with patch("repositories.registry_bridge.build_opener") as opener:
            opener.return_value.open.return_value.__enter__.return_value = BytesIO(
                b'{"token":"internal-harbor-token"}'
            )
            response = self.request(self.token(["pull"]))
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response["X-Harbor-Authorization"], "Bearer internal-harbor-token")
        upstream = opener.return_value.open.call_args.args[0]
        self.assertEqual(parse_qs(urlsplit(upstream.full_url).query)["scope"], [
            "repository:portal/alice/api:pull"
        ])
