"""MCP server entry point (R3): exposes the seven tools over streamable HTTP.

Thin wrapper around Dispatcher; all security logic lives in dispatch.py so it
can be tested without the SDK.

Runs in its own container on the private Docker network, reachable only from
the agent harness (no published host port), and it can reach only the
Backend API.

Headers the harness sends (digital_bazaar_harness/service.py, MCPDispatcher):
  Authorization: Bearer <negotiation credential>   forwarded to the backend
  X-Service-Key: <harness -> MCP key>              checked here
  X-Call-ID:     <call id>                         used as Idempotency-Key

Environment:
  MCP_SERVICE_KEY    key the harness must present (same value as the harness's MCP_SERVICE_KEY)
  BACKEND_MCP_KEY    the backend's `mcp_key` from .local/agent-secrets.json
  BACKEND_URL        default http://backend:8000
  MCP_HOST / MCP_PORT  default 0.0.0.0 / 8000 (harness uses http://mcp:8000/mcp)
  MCP_ALLOWED_HOSTS  Host headers accepted (DNS-rebinding guard), default "mcp:*"
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.transport_security import TransportSecuritySettings

from .backend_client import HttpBackend
from .dispatch import Dispatcher, DispatchError
from .manifest import manifest, verify

log = logging.getLogger("mcp_server")


def _headers(ctx: Any) -> Any:
    request = getattr(ctx, "request", None)
    return getattr(request, "headers", None) or {}


def _credential_from(ctx: Any) -> str | None:
    """The negotiation credential comes from the HTTP header, never from a tool
    argument, so the model cannot see, choose or forge it (C-12)."""
    scheme, _, token = _headers(ctx).get("authorization", "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" and token.strip() else None


def build_server(dispatcher: Dispatcher) -> Server:
    tools = [
        types.Tool(name=m["name"], description=m["description"], input_schema=m["inputSchema"])
        for m in manifest()
    ]

    async def list_tools(ctx, params):
        return types.ListToolsResult(tools=tools)

    async def call_tool(ctx, params):
        headers = _headers(ctx)
        try:
            receipt = dispatcher.dispatch(
                params.name,
                params.arguments,
                _credential_from(ctx),
                headers.get("x-service-key"),
                headers.get("x-call-id"),
            )
        except DispatchError as e:
            log.warning(json.dumps({"event": "dispatch_error", "reason": str(e)}))
            # Generic text: the reason stays in our log, not in the model context.
            return types.CallToolResult(content=[types.TextContent(type="text", text="error")], is_error=True)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=json.dumps(receipt))],
            structured_content=receipt,
            is_error=False,
        )

    return Server("digital-bazaar-tools", on_list_tools=list_tools, on_call_tool=call_tool)


def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    manifest_sha = verify()  # fail closed if the tool manifest was changed without review
    log.info(json.dumps({"event": "startup", "manifest_sha256": manifest_sha}))

    harness_key = os.environ.get("MCP_SERVICE_KEY")
    backend_key = os.environ.get("BACKEND_MCP_KEY")
    if not harness_key or not backend_key:
        raise SystemExit("MCP_SERVICE_KEY and BACKEND_MCP_KEY must be set")
    if harness_key == backend_key:
        raise SystemExit("use different keys for harness->MCP and MCP->backend")

    backend = HttpBackend(os.environ.get("BACKEND_URL", "http://backend:8000"), backend_key)
    server = build_server(Dispatcher(backend, harness_key))

    host = os.environ.get("MCP_HOST", "0.0.0.0")
    app = server.streamable_http_app(
        stateless_http=True,  # no MCP session state: each call stands alone
        json_response=True,
        host=host,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=os.environ.get("MCP_ALLOWED_HOSTS", "mcp:*").split(","),
            allowed_origins=[],
        ),
    )
    uvicorn.run(app, host=host, port=int(os.environ.get("MCP_PORT", "8000")))


if __name__ == "__main__":
    main()
