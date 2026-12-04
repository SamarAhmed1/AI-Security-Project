from typing import Protocol


class AgentPort(Protocol):
    def reply(self, negotiation_id: int, message: str) -> str: ...


class IngestionPort(Protocol):
    def listing_changed(self, listing_id: int, version: int) -> None: ...


class PaymentPort(Protocol):
    def escrow(self, deal_id: int, amount_cents: int) -> str: ...
    def refund(self, refund_id: int, amount_cents: int) -> str: ...


class ShippingPort(Protocol):
    def create_shipment(self, deal_id: int, listing_ids: tuple[int, ...], shipping: str) -> str: ...


class NotificationPort(Protocol):
    def escalation(self, request: dict) -> str: ...


class MockAgent:
    def reply(self, negotiation_id, message):
        return 'Development placeholder: agent is not connected.'


class MockIngestion:
    def listing_changed(self, listing_id, version):
        pass


class MockPayment:
    def escrow(self, deal_id, amount_cents):
        return 'mock_escrowed'

    def refund(self, refund_id, amount_cents):
        return 'mock_refunded'


class MockShipping:
    def create_shipment(self, deal_id, listing_ids, shipping):
        return 'mock_shipment_created'


class MockNotifications:
    def __init__(self):
        self.last_request = None

    def escalation(self, request):
        self.last_request = dict(request)
        return 'mock_notified'


agent = MockAgent()
ingestion = MockIngestion()
payment = MockPayment()
shipping = MockShipping()
notifications = MockNotifications()
