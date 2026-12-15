import json
from io import BytesIO
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

from django.test import SimpleTestCase, override_settings

from .models import Repository
from .registry import RegistryError, get_registry_service


@override_settings(
    REGISTRY_API_URL="http://harbor.internal",
    REGISTRY_API_PROJECT="portal",
    REGISTRY_API_USERNAME="robot-reader",
    REGISTRY_API_PASSWORD="test-password",
)
class HarborRegistryTests(SimpleTestCase):
    def setUp(self):
        self.service = get_registry_service()
        self.repository = Repository(name="api", is_official=True)
        mock = patch.object(self.service.opener, "open")
        self.open = self.enterContext(mock)

    def response(self, data):
        response = MagicMock()
        response.__enter__.return_value = BytesIO(json.dumps(data).encode())
        return response

    def test_lists_pages_and_populates_known_metadata(self):
        self.service.page_size = 1
        self.open.side_effect = [
            self.response([{"digest": "sha256:abc", "size": 5, "tags": [
                {"name": "v1", "push_time": "2026-01-01T12:00:00Z"}
            ]}]),
            self.response([]),
        ]
        tag, = self.service.list_tags(self.repository)
        self.assertEqual((tag.name, tag.digest, tag.size), ("v1", "sha256:abc", 5))
        self.assertEqual(tag.pushed_at.isoformat(), "2026-01-01T12:00:00+00:00")
        request = self.open.call_args_list[1].args[0]
        self.assertIn("page=2", request.full_url)
        self.assertTrue(request.get_header("Authorization").startswith("Basic "))

    def test_missing_repository_is_empty(self):
        self.open.side_effect = HTTPError("http://harbor.internal", 404, "", {}, None)
        self.assertEqual(self.service.list_tags(self.repository), [])

    def test_http_and_connection_errors_are_reported(self):
        for error in (
            HTTPError("http://harbor.internal", 401, "", {}, None),
            HTTPError("http://harbor.internal", 403, "", {}, None),
            HTTPError("http://harbor.internal", 500, "", {}, None),
            URLError("unreachable"),
            TimeoutError(),
        ):
            with self.subTest(error=error):
                self.open.side_effect = error
                with self.assertRaises(RegistryError):
                    self.service.list_tags(self.repository)

    def test_invalid_payload_is_reported(self):
        for data in (None, {}, [{"tags": [{"name": "latest"}]}]):
            with self.subTest(data=data):
                self.open.return_value = self.response(data)
                with self.assertRaises(RegistryError):
                    self.service.list_tags(self.repository)

    def test_missing_page_is_an_error_and_not_a_partial_snapshot(self):
        self.service.page_size = 1
        self.open.side_effect = [
            self.response([{"digest": "sha256:abc", "tags": [{"name": "v1"}]}]),
            HTTPError("http://harbor.internal", 404, "", {}, None),
        ]
        with self.assertRaises(RegistryError):
            self.service.list_tags(self.repository)

    def test_delete_addresses_only_the_requested_tag(self):
        self.open.side_effect = [self.response({"digest": "sha256:abc"}), self.response(None)]
        self.service.delete_tag(self.repository, "v1")
        request = self.open.call_args.args[0]
        self.assertEqual(request.get_method(), "DELETE")
        self.assertTrue(request.full_url.endswith("/artifacts/sha256%3Aabc/tags/v1"))
