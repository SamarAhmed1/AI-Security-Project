import json
from email.message import EmailMessage
from os import getenv
from smtplib import SMTP, SMTPException
from typing import Protocol
from urllib.request import Request, urlopen


class AgentPort(Protocol):
    def reply(self, negotiation_id: int, message: str) -> str: ...


class IngestionPort(Protocol):
    def listing_changed(self, listing_id: int, version: int) -> None: ...


class PaymentPort(Protocol):
    def escrow(self, deal_id: int, amount_cents: int) -> str: ...
    def refund(self, refund_id: int, amount_cents: int) -> str: ...
    def release(self, deal_id: int, amount_cents: int) -> str: ...


class ShippingPort(Protocol):
    def create_shipment(self, deal_id: int, listing_ids: tuple[int, ...], shipping: str) -> str: ...


class NotificationPort(Protocol):
    def escalation(self, request: dict) -> str: ...


class MockAgent:
    def reply(self, negotiation_id, message):
        return 'Development placeholder: agent is not connected.'


class QueuedAgent:
    """Real agent (AGENT_MODE=harness): the buyer message only queues an AgentRun.

    The harness claims it from /internal/agent-runs/claim and publishes the reply
    through /internal/agent/validate-reply, so there is no synchronous reply."""
    def reply(self, negotiation_id, message):
        return None


class MockIngestion:
    def listing_changed(self, listing_id, version):
        pass


class MockPayment:
    def escrow(self, deal_id, amount_cents):
        return 'mock_escrowed'

    def refund(self, refund_id, amount_cents):
        return 'mock_refunded'


    def release(self, deal_id, amount_cents):
        return 'mock_released'


def _post_status(url, payload, service):
    request = Request(
        url, data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'},
    )
    try:
        with urlopen(request, timeout=3) as response:
            status = json.loads(response.read(1024))['status']
        if not isinstance(status, str):
            raise ValueError('Invalid service status')
        return status
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(f'{service} service unavailable') from exc


class EscrowService:
    def __init__(self, url):
        self.url = url.rstrip('/')

    def _request(self, operation, reference, amount_cents):
        return _post_status(f'{self.url}/{operation}',
                            {'reference': reference, 'amount_cents': amount_cents}, 'Escrow')

    def escrow(self, deal_id, amount_cents):
        return self._request('escrow', deal_id, amount_cents)

    def release(self, deal_id, amount_cents):
        return self._request('release', deal_id, amount_cents)

    def refund(self, refund_id, amount_cents):
        return self._request('refund', refund_id, amount_cents)


class MockShipping:
    def create_shipment(self, deal_id, listing_ids, shipping):
        return 'mock_shipment_created'


class ShippingService:
    def __init__(self, url):
        self.url = url.rstrip('/')

    def create_shipment(self, deal_id, listing_ids, shipping):
        return _post_status(f'{self.url}/shipments',
                            {'deal_id': deal_id, 'listing_ids': listing_ids, 'shipping': shipping}, 'Shipping')


class MockNotifications:
    def __init__(self):
        self.last_request = None

    def escalation(self, request):
        self.last_request = dict(request)
        return 'mock_notified'


class MailpitNotifications:
    def __init__(self, host):
        self.host = host

    def escalation(self, request):
        message = EmailMessage()
        message['From'] = 'marketplace@digital-bazaar.test'
        # The marketplace does not store real addresses. Derive a local demo
        # inbox from the trusted seller ID selected by the backend.
        message['To'] = f"seller-{request['seller_id']}@digital-bazaar.test"
        message['Subject'] = request['subject']
        message.set_content(f"Conversation #{request['negotiation_id']} needs seller review.")
        message.add_alternative(request['html_body'], subtype='html')
        try:
            with SMTP(self.host, 1025, timeout=3) as smtp:
                smtp.send_message(message)
        except (OSError, SMTPException) as exc:
            raise RuntimeError('Mailpit SMTP unavailable') from exc
        return 'captured_by_mailpit'


agent = MockAgent()
ingestion = MockIngestion()
escrow_url = getenv('ESCROW_URL')
checkout_url = getenv('CHECKOUT_URL', '').rstrip('/')
shipping_url = getenv('SHIPPING_URL')
mailpit_host = getenv('MAILPIT_SMTP_HOST')
payment = EscrowService(escrow_url) if escrow_url else MockPayment()
shipping = ShippingService(shipping_url) if shipping_url else MockShipping()
notifications = MailpitNotifications(mailpit_host) if mailpit_host else MockNotifications()
