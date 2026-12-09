"""Internal simulator. The marketplace database holds the authoritative ledger."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from hosted_checkout import start_checkout

OPERATIONS = {
    "/escrow": "mock_escrowed",
    "/release": "mock_released",
    "/refund": "mock_refunded",
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/health":
            self.send_error(404)
            return
        self.respond({"status": "ok"})

    def do_POST(self):
        status = OPERATIONS.get(self.path)
        if status is None:
            self.send_error(404)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 512:
                raise ValueError
            request = json.loads(self.rfile.read(size))
            if not isinstance(request, dict) or request.keys() != {"reference", "amount_cents"}:
                raise ValueError
            if any(type(value) is not int or value <= 0 for value in request.values()):
                raise ValueError
        except (ValueError, UnicodeError):
            self.send_error(400)
            return
        self.respond({"status": status})

    def respond(self, payload):
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    start_checkout(8080)
    ThreadingHTTPServer(("0.0.0.0", 8090), Handler).serve_forever()
