"""Browser-facing test-card checkout for the local payment simulator."""
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from os import environ
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

CARD = '4242424242424242'
EXPIRY = '12/34'
CVC = '123'
PAID = {'awaiting_delivery', 'completed'}


def start_checkout(port):
    backend = environ['CHECKOUT_BACKEND_URL'].rstrip('/')
    marketplace = escape(environ['MARKETPLACE_URL'], quote=True)
    key = environ['CHECKOUT_SERVICE_KEY']

    def request_backend(operation, token):
        request = Request(
            f'{backend}/{operation}', data=json.dumps({'token': token}).encode(),
            headers={'Content-Type': 'application/json', 'X-Checkout-Key': key},
        )
        with urlopen(request, timeout=12) as response:
            return json.loads(response.read(2048))

    class Checkout(BaseHTTPRequestHandler):
        def log_message(self, *args):
            # URLs can contain a short-lived checkout token. Never log the URL or card input.
            return

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path == '/marketplace.css':
                stylesheet = Path(__file__).with_name('marketplace.css')
                if not stylesheet.is_file():
                    stylesheet = Path(__file__).resolve().parents[1] / 'frontend' / 'src' / 'styles.css'
                self.send_content(stylesheet.read_bytes(), 'text/css; charset=utf-8')
                return
            if url.path == '/':
                self.page('Complete a purchase', 'Open a confirmed order in Digital Bazaar and choose Continue to payment.')
                return
            if url.path != '/checkout':
                self.page('Page unavailable', 'Return to Digital Bazaar to open checkout.', 404)
                return
            try:
                token = parse_qs(url.query, max_num_fields=4).get('token', [''])[0]
            except ValueError:
                token = ''
            self.show_checkout(token)

        def do_POST(self):
            if self.path != '/checkout':
                self.page('Page unavailable', 'Return to Digital Bazaar to open checkout.', 404)
                return
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= 4096:
                    raise ValueError
                fields = parse_qs(self.rfile.read(size).decode(), max_num_fields=4)
                token = fields.get('token', [''])[0]
                number = fields.get('card', [''])[0].replace(' ', '').replace('-', '')
                expiry = fields.get('expiry', [''])[0].strip()
                cvc = fields.get('cvc', [''])[0].strip()
            except ValueError:
                self.page('Invalid checkout', 'Open a fresh checkout link from your order.', 400)
                return
            if not self.has_token(token):
                return
            # Card fields stay inside this simulator and are only compared to demo values.
            if (number, expiry, cvc) != (CARD, EXPIRY, CVC):
                self.show_checkout(token, 'Use the demo card details shown below.')
                return
            try:
                result = request_backend('pay', token)
            except HTTPError as error:
                if error.code in (403, 404, 409):
                    self.page('Payment unavailable', 'The link expired or the order is no longer payable. Check your order in Digital Bazaar.', error.code)
                else:
                    self.page('Payment status unavailable', 'Check your order before trying again.', 503)
                return
            except (OSError, ValueError):
                self.page('Payment status unavailable', 'Check your order before trying again.', 503)
                return
            self.success(result['deal_id'])

        def has_token(self, token):
            if 20 <= len(token) <= 2048:
                return True
            self.page('Checkout link required', 'Open a fresh checkout link from your order.', 400)
            return False

        def show_checkout(self, token, message=''):
            if not self.has_token(token):
                return
            try:
                result = request_backend('preview', token)
            except HTTPError as error:
                self.page('Checkout unavailable', 'Return to your order and open a fresh checkout link.', error.code)
                return
            except (OSError, ValueError):
                self.page('Checkout unavailable', 'Return to your order and try again.', 503)
                return
            if result['status'] in PAID:
                self.success(result['deal_id'])
                return
            if result['status'] != 'ready_for_payment':
                self.page('Order unavailable', 'This order is no longer awaiting payment.', 409)
                return
            dollars, cents = divmod(result['amount_cents'], 100)
            amount = f'${dollars:,}.{cents:02}'
            error = f'<p role="alert" class="error">{escape(message)}</p>' if message else ''
            form = f"""
              <p class="order">Order #{result['deal_id']}<strong>{amount}</strong></p>
              <p class="demo">Test card only. Enter <strong>4242 4242 4242 4242</strong>,
              expiry <strong>{EXPIRY}</strong>, and security code <strong>{CVC}</strong>.</p>
              {error}
              <form method="post" action="/checkout" autocomplete="off">
                <input type="hidden" name="token" value="{escape(token, quote=True)}">
                <label>Card number <input name="card" inputmode="numeric" maxlength="23" required></label>
                <div class="fields">
                  <label>Expiry <input name="expiry" placeholder="MM/YY" maxlength="5" required></label>
                  <label>Security code <input name="cvc" inputmode="numeric" maxlength="3" required></label>
                </div>
                <button>Pay {amount} in simulation</button>
              </form>"""
            self.page('Card payment', '', content=form)

        def success(self, deal_id):
            self.page('Simulated payment complete',
                      f'Funds for order #{deal_id} are in simulated escrow. Check Orders to see your shipment or confirm delivery.')

        def page(self, title, message, status=200, content=''):
            description = f'<p>{escape(message)}</p>' if message else ''
            document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} | Digital Bazaar Payments</title>
<link rel="stylesheet" href="/marketplace.css">
<style>
.checkout-page {{background:var(--soft);min-height:100vh}}
.checkout-header {{justify-content:space-between}}
.checkout-shell {{max-width:560px;padding-top:36px;padding-bottom:40px}}
.checkout-panel {{margin-bottom:0;padding:clamp(20px,5vw,30px)}}
.checkout-panel h1 {{margin:0 0 18px;font-size:clamp(25px,6vw,32px);line-height:1.2;letter-spacing:-.65px}}
.order {{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:0;padding:0 0 16px;border-bottom:1px solid var(--line);color:var(--muted)}}
.order strong {{color:var(--ink);font-size:24px}}
.demo {{background:var(--blue-soft);border-radius:8px;padding:10px 13px;font-size:13px}}
.error {{color:#c7211f;background:var(--red-soft);border-radius:8px;padding:10px 13px;font-size:14px}}
.fields {{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}}
.checkout-panel form > button {{width:100%}}
.checkout-return {{display:inline-block;margin-top:18px;font-size:14px;font-weight:700}}
@media (max-width:550px) {{
  .checkout-header, .checkout-shell {{padding-right:16px;padding-left:16px}}
  .checkout-header {{gap:12px}}
  .checkout-shell {{padding-top:20px}}
}}
</style></head><body class="checkout-page">
<header class="site-header"><div class="color-bar"></div><div class="shell header-inner checkout-header">
<a class="brand" href="{marketplace}" aria-label="Digital Bazaar home">
<svg class="brand-mark" viewBox="0 0 40 40" aria-hidden="true">
<rect x="1" y="1" width="18" height="18" rx="5" fill="#e53238"/>
<rect x="21" y="1" width="18" height="18" rx="5" fill="#3665f3"/>
<rect x="1" y="21" width="18" height="18" rx="5" fill="#f5af02"/>
<rect x="21" y="21" width="18" height="18" rx="5" fill="#86b817"/>
</svg><span class="brand-word">digital<b>bazaar</b></span></a>
<span class="demo-pill"><span class="dot" aria-hidden="true"></span>Demo checkout</span>
</div></header>
<main class="shell checkout-shell"><section class="panel checkout-panel" aria-labelledby="checkout-title">
<h1 id="checkout-title">{escape(title)}</h1>{description}{content}
<a class="checkout-return" href="{marketplace}">Back to Digital Bazaar</a>
</section></main></body></html>"""
            self.send_content(document.encode(), 'text/html; charset=utf-8', status)

        def send_content(self, body, content_type, status=200):
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Security-Policy',
                             "default-src 'none'; style-src 'self' 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(('0.0.0.0', port), Checkout)
    Thread(target=server.serve_forever, daemon=True).start()
    return server
