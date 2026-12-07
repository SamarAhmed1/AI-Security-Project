"""The only way out of the MCP server: HTTP calls to the Backend API.

The MCP server has no database credentials, no signing key and no access to
payment, shipping or e-mail services. Every tool call becomes one POST to the
backend's agent-tool routes (app/api/offers.py, app/api/negotiations.py). The
backend (app/security/agent_identity.py: agent_only, app/services/agent_tools.py:
execute) re-checks the service key, the signed credential and its scope, the
per-step allow-list, the kill switch, budgets and the price/policy rules, and
writes the audit log (C-10, C-11, C-12, C-13, C-19, C-33).

Request sent for each tool call:
  POST {BACKEND_URL}/internal/negotiations/{nid}/tools/{tool}   (make_offer, create_bundle,
                                                                 escalate_to_seller, update_listing)
  POST {BACKEND_URL}/internal/offers/{oid}/tools/{tool}         (set_shipping_terms,
                                                                 create_price_hold, accept_deal)
    X-MCP-Key:       backend's `mcp_key`                 (MCP service identity)
    Authorization:   Bearer <negotiation credential>      (backend-signed, C-12)
    Idempotency-Key: 8-128 chars                          (required by the backend, C-20)
    X-Request-ID:    joins MCP and backend logs
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol

MAX_RESPONSE_BYTES = 64 * 1024
TIMEOUT_SECONDS = 10


@dataclass
class BackendResponse:
    http_status: int
    body: dict[str, Any]
    failure_reason: str | None = None


class Backend(Protocol):
    def post(
        self, path: str, body: dict[str, Any] | None, credential: str, idempotency_key: str, request_id: str
    ) -> BackendResponse: ...


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow redirects: a redirect could send the credential elsewhere."""

    def redirect_request(self, *a, **kw):
        return None


class HttpBackend:
    def __init__(self, base_url: str, mcp_key: str):
        if not base_url.startswith(("http://", "https://")):
            raise ValueError("BACKEND_URL must be http(s)")
        self._base = base_url.rstrip("/")
        self._mcp_key = mcp_key
        self._opener = urllib.request.build_opener(_NoRedirect)

    def post(self, path, body, credential, idempotency_key, request_id):
        req = urllib.request.Request(
            self._base + path,
            data=json.dumps(body).encode() if body is not None else b"",
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-MCP-Key": self._mcp_key,
                "Authorization": f"Bearer {credential}",
                "Idempotency-Key": idempotency_key,
                "X-Request-ID": request_id,
            },
        )
        try:
            with self._opener.open(req, timeout=TIMEOUT_SECONDS) as resp:
                status, raw = resp.status, resp.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as e:
            with e:
                status, raw = e.code, e.read(MAX_RESPONSE_BYTES + 1)
        except (urllib.error.URLError, OSError) as error:
            timed_out = isinstance(error, TimeoutError) or isinstance(getattr(error, 'reason', None), TimeoutError)
            return BackendResponse(503, {}, 'backend_timeout' if timed_out else 'backend_connection_failed')
        if len(raw) > MAX_RESPONSE_BYTES:
            return BackendResponse(502, {})
        try:
            parsed = json.loads(raw or b"{}")
        except ValueError:
            parsed = {}
        return BackendResponse(status, parsed if isinstance(parsed, dict) else {})
