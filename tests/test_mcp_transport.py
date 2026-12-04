"""Live MCP transport: the harness's MCPDispatcher talks streamable HTTP to the
real MCP server app (mcp==2.3.0) on a local port. Only the backend behind the
MCP server is faked. Catches SDK API drift between the two sides."""
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip('mcp')
uvicorn = pytest.importorskip('uvicorn')
from mcp.server.transport_security import TransportSecuritySettings  # noqa: E402

from mcp_server.backend_client import BackendResponse  # noqa: E402
from mcp_server.dispatch import Dispatcher  # noqa: E402
from mcp_server.server import build_server  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'digital_bazaar_harness'))
from harness import Scope  # noqa: E402
from service import MCPDispatcher  # noqa: E402

KEY = 'harness-to-mcp-' + 'k' * 40
# Unsigned JWT-shaped token: the MCP server only reads negotiation_id for routing;
# the (faked) backend is what verifies signatures.
CREDENTIAL = 'e30.eyJuZWdvdGlhdGlvbl9pZCI6IDd9.sig'


class FakeBackend:
    def __init__(self):
        self.calls = []

    def post(self, path, body, credential, idempotency_key, request_id):
        self.calls.append((path, body, credential, idempotency_key))
        if body and body.get('price_cents', 0) < 20000:
            return BackendResponse(409, {'detail': 'policy'})
        return BackendResponse(200, {'id': 11, 'price_cents': body['price_cents'], 'reserve_cents': 1})


@pytest.fixture(scope='module')
def mcp_url():
    backend = FakeBackend()
    app = build_server(Dispatcher(backend, KEY)).streamable_http_app(
        stateless_http=True, json_response=True, host='127.0.0.1',
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True,
                                                     allowed_hosts=['127.0.0.1:*'], allowed_origins=[]))
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='warning'))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f'http://127.0.0.1:{port}/mcp', backend
    server.should_exit = True
    thread.join(5)


def scope():
    return Scope('1', '1', '2', '7', 'run-1', '5', CREDENTIAL)


def test_harness_client_gets_structured_receipt_over_http(mcp_url):
    url, backend = mcp_url
    receipt = MCPDispatcher(url, KEY).call(scope(), 'make_offer', {'price_cents': 28500}, 'call-0001', 10)
    assert receipt == {'status': 'approved', 'offer_id': '11', 'price_cents': 28500}  # no reserve_cents
    path, body, credential, idem = backend.calls[-1]
    assert path == '/internal/negotiations/7/tools/make_offer' and credential == CREDENTIAL and idem == 'call-0001'


def test_backend_refusal_is_a_generic_rejected_receipt(mcp_url):
    url, _ = mcp_url
    assert MCPDispatcher(url, KEY).call(scope(), 'make_offer', {'price_cents': 15000}, 'call-0002', 10) == {'status': 'rejected'}


def test_wrong_harness_key_is_an_mcp_error(mcp_url):
    url, _ = mcp_url
    with pytest.raises(Exception):
        MCPDispatcher(url, 'wrong-key-' + 'x' * 30).call(scope(), 'make_offer', {'price_cents': 28500}, 'call-0003', 10)
