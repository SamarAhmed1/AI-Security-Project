"""Internal shipping simulator. Order state stays in the marketplace database."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def valid_shipment(payload):
    if not isinstance(payload, dict) or payload.keys() != {"deal_id", "listing_ids", "shipping"}:
        return False
    ids = payload["listing_ids"]
    return (
        type(payload["deal_id"]) is int and payload["deal_id"] > 0
        and isinstance(ids, list) and 1 <= len(ids) <= 10
        and all(type(item) is int and item > 0 for item in ids)
        and len(set(ids)) == len(ids)
        and payload["shipping"] in ("standard", "free")
    )


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            self.respond("ok")
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != "/shipments":
            self.send_error(404)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(size)) if 0 < size <= 512 else None
            if not valid_shipment(payload):
                raise ValueError
        except ValueError:
            self.send_error(400)
            return
        self.respond("mock_shipment_created")

    def respond(self, status):
        body = json.dumps({"status": status}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8091), Handler).serve_forever()
