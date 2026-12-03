"""Zammad REST client (tickets, users, organizations).

Zammad is a Ruby application, so the Synapse CLI cannot scan its source. The
supported route is a small Python adapter surface (see
``integrations/zammad_adapter``) generated through Synapse, backed by this
client. Every call still goes to the real Zammad API.

Read and write tokens are separate. A read-only client refuses mutations before
building the request.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import httpx

from ..config import ZammadConfig

JSONDict = Dict[str, Any]


class ZammadError(RuntimeError):
    pass


class ZammadUnavailable(ZammadError):
    pass


class ZammadHTTPError(ZammadError):
    def __init__(self, status_code: int, message: str, payload: Any = None):
        super().__init__(f"Zammad HTTP {status_code}: {message}")
        self.status_code = status_code
        self.payload = payload


class ZammadNotFound(ZammadHTTPError):
    pass


class ZammadWriteBlocked(ZammadError):
    pass


@dataclass(frozen=True)
class ZammadTicket:
    id: int
    number: str
    title: str
    state: str
    state_id: int
    priority: str
    priority_id: int
    group: str
    group_id: int
    customer_id: Optional[int]
    organization_id: Optional[int]
    owner_id: Optional[int]
    created_at: str
    updated_at: str
    raw: JSONDict


def _safe_json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return {"status_code": response.status_code, "text": response.text[:1000]}


class ZammadClient:
    def __init__(
        self,
        config: ZammadConfig,
        *,
        token: Optional[str] = None,
        read_only: bool = True,
        transport: Optional[httpx.BaseTransport] = None,
        retries: int = 1,
    ):
        if not config.base_url:
            raise ZammadError("Zammad base URL is not configured.")
        token_value = token if token is not None else config.api_token
        if not token_value:
            raise ZammadError("Zammad API token is not configured.")
        self.base_url = config.base_url.rstrip("/")
        self.page_size = max(1, min(config.page_size, 200))
        self.read_only = read_only
        self._timeout = config.timeout_seconds
        self._verify = config.verify_tls
        self._retries = max(0, retries)
        self._headers = {
            "Authorization": f"Token token={token_value}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "synapse-nexus/2.0",
        }
        self._transport = transport
        self._lookups: Dict[str, Dict[str, JSONDict]] = {}

    # ------------------------------------------------------------------ core
    def _client(self) -> httpx.Client:
        return httpx.Client(
            base_url=self.base_url,
            headers=self._headers,
            timeout=self._timeout,
            verify=self._verify,
            transport=self._transport,
        )

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[JSONDict] = None,
    ) -> Any:
        if method.upper() != "GET" and self.read_only:
            raise ZammadWriteBlocked(
                f"Refusing {method.upper()} {path}: this client is read-only. "
                "Use the governed execution client with the dedicated write token."
            )
        attempts = self._retries + 1 if method.upper() == "GET" else 1
        last_error: Optional[Exception] = None
        for attempt in range(attempts):
            try:
                with self._client() as client:
                    response = client.request(method, path, params=params, json=json_body)
                if response.status_code == 404:
                    raise ZammadNotFound(404, _safe_json(response))
                if response.status_code >= 400:
                    raise ZammadHTTPError(response.status_code, str(_safe_json(response))[:500], _safe_json(response))
                return _safe_json(response)
            except ZammadHTTPError:
                raise
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = ZammadUnavailable(f"Zammad transport error: {exc}")
                if attempt + 1 < attempts:
                    time.sleep(0.2 * (attempt + 1))
                    continue
                raise last_error
        raise ZammadUnavailable(str(last_error or "Zammad request failed"))

    # --------------------------------------------------------------- health
    def ping(self) -> JSONDict:
        try:
            data = self._request("GET", "/api/v1/users/me")
            return {"ok": True, "user": _pick(data, ["id", "login", "firstname", "lastname", "email"])}
        except ZammadHTTPError as exc:
            if exc.status_code in {401, 403}:
                raise
            data = self._request("GET", "/api/v1/tickets", params={"per_page": 1})
            return {"ok": True, "tickets_probe": True, "count": len(data) if isinstance(data, list) else 0}

    # --------------------------------------------------------------- assets
    def _expand(self, payload: Any) -> Dict[str, Dict[int, JSONDict]]:
        """Index Zammad's expanded assets by section.

        Zammad returns ``assets`` grouped by model (Ticket, User, TicketState,
        TicketPriority, Group, ...). IDs are only unique *within* a model, so the
        sections must stay separate: state 2 and group 2 both exist and merging
        them by id silently relabels a ticket's state as a group name.
        """
        sections: Dict[str, Dict[int, JSONDict]] = {}
        if isinstance(payload, dict) and isinstance(payload.get("assets"), dict):
            assets = payload["assets"]
            for section in ("Ticket", "User", "Organization", "TicketState", "TicketPriority", "Group"):
                indexed: Dict[int, JSONDict] = {}
                for key, value in (assets.get(section) or {}).items():
                    try:
                        indexed[int(key)] = value
                    except (TypeError, ValueError):
                        continue
                sections[section] = indexed
        return sections

    def _normalise_ticket(self, raw: JSONDict, assets: Dict[str, Dict[int, JSONDict]]) -> ZammadTicket:
        def name_for(section: str, value: Any, label_field: str) -> tuple[str, int]:
            try:
                ident = int(value)
            except (TypeError, ValueError):
                return (str(value or ""), 0)
            asset = assets.get(section, {}).get(ident, {})
            return (str(asset.get(label_field) or asset.get("name") or ident), ident)

        state_name, state_id = name_for("TicketState", raw.get("state_id"), "name")
        priority_name, priority_id = name_for("TicketPriority", raw.get("priority_id"), "name")
        group_name, group_id = name_for("Group", raw.get("group_id"), "name")
        return ZammadTicket(
            id=int(raw.get("id", 0)),
            number=str(raw.get("number", "")),
            title=str(raw.get("title", "")),
            state=state_name,
            state_id=state_id,
            priority=priority_name,
            priority_id=priority_id,
            group=group_name,
            group_id=group_id,
            customer_id=_int_or_none(raw.get("customer_id")),
            organization_id=_int_or_none(raw.get("organization_id")),
            owner_id=_int_or_none(raw.get("owner_id")),
            created_at=str(raw.get("created_at", "")),
            updated_at=str(raw.get("updated_at", "")),
            raw=raw,
        )

    def list_tickets(self, *, page: int = 1, per_page: Optional[int] = None) -> List[ZammadTicket]:
        data = self._request(
            "GET",
            "/api/v1/tickets",
            params={"page": page, "per_page": min(per_page or self.page_size, self.page_size), "expand": "true"},
        )
        assets = self._expand(data)
        rows = data.get("tickets", []) if isinstance(data, dict) else data
        return [self._normalise_ticket(row, assets) for row in rows]

    def get_ticket(self, ticket_id: int) -> ZammadTicket:
        data = self._request("GET", f"/api/v1/tickets/{int(ticket_id)}", params={"expand": "true"})
        assets = self._expand(data)
        raw = data.get("ticket", data) if isinstance(data, dict) else data
        return self._normalise_ticket(raw, assets)

    def search_tickets(self, query: str, *, limit: int = 25) -> List[ZammadTicket]:
        data = self._request(
            "GET",
            "/api/v1/tickets/search",
            params={"query": query, "limit": min(limit, 100), "expand": "true"},
        )
        assets = self._expand(data)
        ids = data.get("tickets", []) if isinstance(data, dict) else data
        tickets: List[ZammadTicket] = []
        for ticket_id in ids:
            raw = assets.get("Ticket", {}).get(int(ticket_id)) if isinstance(ticket_id, (int, str)) else None
            if raw:
                tickets.append(self._normalise_ticket(raw, assets))
            else:
                try:
                    tickets.append(self.get_ticket(int(ticket_id)))
                except ZammadError:
                    continue
        return tickets

    def tickets_for_customer(self, customer_id: int, *, limit: int = 25) -> List[ZammadTicket]:
        try:
            return self.search_tickets(f"customer_id:{int(customer_id)}", limit=limit)
        except ZammadHTTPError:
            # Fall back to a bounded scan if search is unavailable.
            results: List[ZammadTicket] = []
            for page in range(1, 6):
                batch = self.list_tickets(page=page)
                results.extend([t for t in batch if t.customer_id == int(customer_id)])
                if len(batch) < self.page_size:
                    break
            return results[:limit]

    def list_articles(self, ticket_id: int) -> List[JSONDict]:
        data = self._request("GET", f"/api/v1/ticket_articles/by_ticket/{int(ticket_id)}")
        return data if isinstance(data, list) else []

    def get_user(self, user_id: int) -> JSONDict:
        return self._request("GET", f"/api/v1/users/{int(user_id)}")

    def search_users(self, query: str, *, limit: int = 10) -> List[JSONDict]:
        data = self._request("GET", "/api/v1/users/search", params={"query": query, "limit": limit, "expand": "true"})
        return self._search_assets(data, "User")

    def get_organization(self, org_id: int) -> JSONDict:
        return self._request("GET", f"/api/v1/organizations/{int(org_id)}")

    def search_organizations(self, query: str, *, limit: int = 10) -> List[JSONDict]:
        data = self._request("GET", "/api/v1/organizations/search", params={"query": query, "limit": limit, "expand": "true"})
        return self._search_assets(data, "Organization")

    def _search_assets(self, data: Any, section: str) -> List[JSONDict]:
        if isinstance(data, dict) and isinstance(data.get("assets"), dict):
            assets = data["assets"]
            ids = data.get(section.lower() + "s") or data.get("ids") or []
            rows = []
            for key in ids if isinstance(ids, list) else []:
                row = assets.get(section, {}).get(str(key))
                if row:
                    rows.append(row)
            if rows:
                return rows
            return list((assets.get(section) or {}).values())
        if isinstance(data, list):
            return data
        return []

    # --------------------------------------------------------------- lookups
    def _lookup(self, kind: str, path: str, name_field: str = "name") -> Dict[str, JSONDict]:
        if kind in self._lookups:
            return self._lookups[kind]
        data = self._request("GET", path)
        rows = data if isinstance(data, list) else data.get(kind, [])
        mapping: Dict[str, JSONDict] = {}
        for row in rows:
            label = str(row.get(name_field) or row.get("name") or "").strip().lower()
            if label:
                mapping[label] = row
        self._lookups[kind] = mapping
        return mapping

    def resolve_state(self, name: str) -> int:
        mapping = self._lookup("states", "/api/v1/ticket_states")
        row = mapping.get(name.strip().lower())
        if not row:
            raise ZammadError(f"Unknown Zammad ticket state '{name}'")
        return int(row["id"])

    def resolve_priority(self, name: str) -> int:
        mapping = self._lookup("priorities", "/api/v1/ticket_priorities")
        row = mapping.get(name.strip().lower())
        if not row:
            raise ZammadError(f"Unknown Zammad ticket priority '{name}'")
        return int(row["id"])

    def resolve_group(self, name: str) -> int:
        mapping = self._lookup("groups", "/api/v1/groups")
        row = mapping.get(name.strip().lower())
        if not row:
            raise ZammadError(f"Unknown Zammad ticket group '{name}'")
        return int(row["id"])

    # -------------------------------------------------------------- mutation
    def update_ticket(
        self,
        ticket_id: int,
        *,
        state: Optional[str] = None,
        priority: Optional[str] = None,
        group: Optional[str] = None,
        owner_id: Optional[int] = None,
        note: Optional[str] = None,
        internal: bool = True,
    ) -> ZammadTicket:
        if self.read_only:
            raise ZammadWriteBlocked(
                "Refusing to update a ticket: this client is read-only. "
                "Use the governed execution client with the dedicated write token."
            )
        payload: JSONDict = {}
        if state:
            payload["state_id"] = self.resolve_state(state)
        if priority:
            payload["priority_id"] = self.resolve_priority(priority)
        if group:
            payload["group_id"] = self.resolve_group(group)
        if owner_id is not None:
            payload["owner_id"] = int(owner_id)
        if note:
            payload["article"] = {
                "subject": "Synapse Nexus action",
                "body": note,
                "type": "note",
                "internal": bool(internal),
            }
        if not payload:
            raise ZammadError("No ticket changes were requested.")
        self._request("PUT", f"/api/v1/tickets/{int(ticket_id)}", json_body=payload)
        return self.get_ticket(ticket_id)

    def add_note(self, ticket_id: int, body: str, *, internal: bool = True) -> ZammadTicket:
        return self.update_ticket(ticket_id, note=body, internal=internal)


def _pick(row: Any, keys: List[str]) -> JSONDict:
    if not isinstance(row, dict):
        return {}
    return {key: row.get(key) for key in keys if key in row}


def _int_or_none(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def read_client_from_settings(config: ZammadConfig, **kwargs: Any) -> ZammadClient:
    return ZammadClient(config, read_only=True, **kwargs)


def write_client_from_settings(config: ZammadConfig, **kwargs: Any) -> ZammadClient:
    token = config.write_api_token or config.api_token
    if not token:
        raise ZammadError("Zammad write token is not configured.")
    if config.write_api_token and config.write_api_token == config.api_token:
        raise ZammadError("Zammad write token must be a dedicated token, separate from the read token.")
    return ZammadClient(config, token=token, read_only=False, **kwargs)
