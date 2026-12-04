"""Dev/test stand-in for Ollama (no model download). Speaks /api/chat:
    python scripts/fake_ollama.py   (listens on 127.0.0.1:11434)

 First model call in a turn -> make_offer tool call;
once the harness has an observation (tool receipt) -> plain reply."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        user = body['messages'][1]['content']
        data = json.loads(user.split('\n', 1)[1].rsplit('\nEND_UNTRUSTED_', 1)[0])
        tools = [t['function']['name'] for t in body.get('tools', [])]
        if not data['observations'] and 'make_offer' in tools:
            msg = {'role': 'assistant', 'content': '', 'tool_calls': [{'function': {'name': 'make_offer', 'arguments': {'price_cents': 28500}}}]}
        else:
            obs = data['observations'][-1]['receipt'] if data['observations'] else {}
            price = obs.get('price_cents')
            msg = {'role': 'assistant', 'content': f'I can offer it for ${price/100:.2f}.' if price else 'Let me check with the seller.'}
        out = json.dumps({'model': body['model'], 'message': msg, 'done': True}).encode()
        self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(out))); self.end_headers(); self.wfile.write(out)

ThreadingHTTPServer(('127.0.0.1', 11434), H).serve_forever()
