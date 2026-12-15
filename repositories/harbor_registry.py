import base64
import json
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings
from django.utils.dateparse import parse_datetime

from .registry import RegistryError, RegistryService, TagMetadata


MISSING = object()


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class DistributionRegistry(RegistryService):
    """Read and manage tags in a dedicated private Harbor project."""

    page_size = 100

    def __init__(self):
        self.url = settings.REGISTRY_API_URL.rstrip("/")
        self.project = settings.REGISTRY_API_PROJECT
        username = settings.REGISTRY_API_USERNAME
        password = settings.REGISTRY_API_PASSWORD
        if not all((self.url, self.project, username, password)):
            raise RegistryError("Harbor API configuration is incomplete.")
        encoded = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
        self.authorization = f"Basic {encoded}"
        self.opener = build_opener(NoRedirects())

    def _artifacts_path(self, repository):
        project = quote(self.project, safe="")
        # Harbor requires encoded slashes in nested repository names to be escaped twice.
        name = quote(quote(repository.full_name, safe=""), safe="")
        return f"/api/v2.0/projects/{project}/repositories/{name}/artifacts"

    def _request(self, path, method="GET", allow_missing=False):
        request = Request(
            self.url + path, method=method,
            headers={"Authorization": self.authorization, "Accept": "application/json"},
        )
        try:
            with self.opener.open(request, timeout=5) as response:
                if method == "DELETE":
                    return None
                return json.load(response)
        except HTTPError as error:
            if error.code == 404 and allow_missing:
                return MISSING
            raise RegistryError(f"Harbor API returned HTTP {error.code}.") from error
        except (URLError, OSError, ValueError) as error:
            raise RegistryError("Could not read a valid response from Harbor.") from error

    def list_tags(self, repository):
        path = self._artifacts_path(repository)
        tags = {}
        page = 1
        while True:
            query = urlencode({"page": page, "page_size": self.page_size, "with_tag": "true"})
            artifacts = self._request(f"{path}?{query}", allow_missing=page == 1)
            if artifacts is MISSING:
                return []
            if not isinstance(artifacts, list):
                raise RegistryError("Harbor returned an invalid artifact list.")
            for artifact in artifacts:
                try:
                    digest = artifact["digest"]
                    if not isinstance(digest, str) or not digest:
                        raise ValueError
                    for tag in artifact.get("tags") or []:
                        name = tag["name"]
                        if not isinstance(name, str) or not name:
                            raise ValueError
                        size = artifact.get("size")
                        if size is not None and (type(size) is not int or size < 0):
                            raise ValueError
                        push_time = tag.get("push_time")
                        if name in tags:
                            raise ValueError
                        tags[name] = TagMetadata(
                            name=name, digest=digest, size=size,
                            pushed_at=parse_datetime(push_time) if push_time else None,
                        )
                except (AttributeError, TypeError, KeyError, ValueError) as error:
                    raise RegistryError("Harbor returned invalid tag metadata.") from error
            if len(artifacts) < self.page_size:
                return list(tags.values())
            page += 1

    def delete_tag(self, repository, name):
        reference = quote(name, safe="")
        path = self._artifacts_path(repository)
        artifact = self._request(f"{path}/{reference}", allow_missing=True)
        if artifact is MISSING:
            return
        if not isinstance(artifact, dict) or not isinstance(artifact.get("digest"), str):
            raise RegistryError("Harbor returned an invalid artifact.")
        digest = quote(artifact["digest"], safe="")
        self._request(f"{path}/{digest}/tags/{reference}", method="DELETE", allow_missing=True)
