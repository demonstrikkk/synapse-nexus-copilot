"""Gitea REST client.

Gitea is a real, independently developed Git service with a documented REST API
at ``/api/v1``. Nexus uses one repository as the support desk: issues are the
support tickets and labels carry the customer identifier (``cust:<code>``) plus
priority and desk markers.

Two tokens are supported by design:

* a read token (``GITEA_TOKEN``) for discovery and investigation;
* a dedicated write token (``GITEA_WRITE_TOKEN``) used only by the governed
  execution engine.

A client constructed with ``read_only=True`` refuses every mutating call before
the request is built.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import httpx

from ..config import GiteaConfig

JSONDict = Dict[str, Any]


class GiteaError(RuntimeError):
    """Base class for Gitea integration failures."""


class GiteaUnavailable(GiteaError):
    """Transport-level failure: DNS, timeout, connection refused."""


class GiteaHTTPError(GiteaError):
    def __init__(self, status_code: int, message: str, endpoint: str = ""):
        super().__init__(f"{endpoint or 'Gitea'} -> HTTP {status_code}: {message}")
        self.status_code = status_code
        self.endpoint = endpoint


class GiteaNotFound(GiteaHTTPError):
    def __init__(self, status_code: int, message: str, endpoint: str = ""):
        super().__init__(status_code, message, endpoint)


class GiteaWriteBlocked(GiteaError):
    """Raised when a read-only client is asked to mutate state."""


def _int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def normalise_issue(row: JSONDict) -> JSONDict:
    labels = [
        label.get("name") if isinstance(label, dict) else str(label)
        for label in row.get("labels") or []
    ]
    user = row.get("user") or {}
    return {
        "number": _int(row.get("number")),
        "title": row.get("title") or "",
        "body": row.get("body") or "",
        "state": (row.get("state") or "").lower(),
        "labels": [name for name in labels if name],
        "author": user.get("login") or "",
        "comments": _int(row.get("comments")) or 0,
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
        "url": row.get("html_url") or "",
    }


def normalise_comment(row: JSONDict) -> JSONDict:
    user = row.get("user") or {}
    return {
        "id": _int(row.get("id")),
        "body": row.get("body") or "",
        "author": user.get("login") or "",
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


class GiteaClient:
    def __init__(
        self,
        config: GiteaConfig,
        *,
        token: Optional[str] = None,
        read_only: bool = True,
        transport: Optional[httpx.BaseTransport] = None,
    ):
        self.config = config
        self.read_only = read_only
        self.base_url = config.base_url.rstrip("/")
        self.owner = config.owner
        self.repo = config.repo
        self._token = token or config.token
        self._client = httpx.Client(
            base_url=self.base_url + "/api/v1",
            headers={
                "Authorization": f"token {self._token}",
                "Accept": "application/json",
                "User-Agent": "synapse-nexus/4",
            },
            timeout=config.timeout_seconds,
            verify=config.verify_tls,
            transport=transport,
        )

    # ------------------------------------------------------------------ plumbing
    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "GiteaClient":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Any] = None,
    ) -> Any:
        if self.read_only and method.upper() not in {"GET", "HEAD"}:
            raise GiteaWriteBlocked(f"Refusing {method} {path}: this client is read-only.")
        clean_params = {
            key: value
            for key, value in (params or {}).items()
            if value not in (None, "")
        }
        try:
            response = self._client.request(
                method.upper(), path, params=clean_params, json=json_body
            )
        except httpx.HTTPError as exc:
            raise GiteaUnavailable(f"Gitea request failed: {exc}") from exc

        if response.status_code == 404:
            raise GiteaNotFound(404, "record not found", f"{method} {path}")
        if response.status_code >= 400:
            raise GiteaHTTPError(response.status_code, response.text[:400], f"{method} {path}")
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise GiteaHTTPError(
                response.status_code, "response was not JSON", f"{method} {path}"
            ) from exc

    @property
    def _repo_path(self) -> str:
        return f"/repos/{self.owner}/{self.repo}"

    # -------------------------------------------------------------------- health
    def whoami(self) -> JSONDict:
        user = self._request("GET", "/user")
        if not isinstance(user, dict):
            return {"user": "unknown"}
        return {
            "user": user.get("login") or "unknown",
            "id": _int(user.get("id")),
            "admin": bool(user.get("is_admin")),
        }

    def ping(self) -> JSONDict:
        return self.whoami()

    def repository(self) -> JSONDict:
        row = self._request("GET", self._repo_path)
        if not isinstance(row, dict):
            raise GiteaNotFound(404, "repository not found", f"GET {self._repo_path}")
        return {
            "owner": self.owner,
            "repo": self.repo,
            "full_name": row.get("full_name") or f"{self.owner}/{self.repo}",
            "open_issues": _int(row.get("open_issues_count")) or 0,
            "updated_at": row.get("updated_at"),
        }

    # -------------------------------------------------------------------- issues
    def list_issues(
        self,
        state: str = "open",
        label: str = "",
        limit: int = 50,
    ) -> List[JSONDict]:
        rows = self._request(
            "GET",
            f"{self._repo_path}/issues",
            params={
                "state": state,
                "type": "issues",
                "labels": label,
                "limit": limit,
                "page": 1,
            },
        )
        return [normalise_issue(row) for row in rows or [] if isinstance(row, dict)][:limit]

    def get_issue(self, number: Any) -> JSONDict:
        row = self._request("GET", f"{self._repo_path}/issues/{int(number)}")
        if not isinstance(row, dict):
            raise GiteaNotFound(404, "issue not found", f"GET issue {number}")
        return normalise_issue(row)

    def list_comments(self, number: Any) -> List[JSONDict]:
        rows = self._request("GET", f"{self._repo_path}/issues/{int(number)}/comments")
        return [normalise_comment(row) for row in rows or [] if isinstance(row, dict)]

    def list_labels(self) -> List[JSONDict]:
        rows = self._request("GET", f"{self._repo_path}/labels")
        return [
            {
                "id": _int(row.get("id")),
                "name": row.get("name") or "",
                "color": row.get("color") or "",
                "description": row.get("description") or "",
            }
            for row in rows or []
            if isinstance(row, dict)
        ]

    # --------------------------------------------------------------- mutations
    def create_comment(self, number: Any, body: str) -> JSONDict:
        if self.read_only:
            raise GiteaWriteBlocked("create_comment requires write credentials.")
        if not body.strip():
            raise GiteaError("A comment body is required.")
        created = self._request(
            "POST",
            f"{self._repo_path}/issues/{int(number)}/comments",
            json_body={"body": body},
        )
        if not isinstance(created, dict):
            raise GiteaHTTPError(502, "unexpected comment response", "POST comment")
        return normalise_comment(created)
