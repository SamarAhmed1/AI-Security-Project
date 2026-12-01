from typing import Protocol
class AgentPort(Protocol):
    def reply(self, negotiation_id:int, message:str)->str: ...
class IngestionPort(Protocol):
    def listing_changed(self, listing_id:int, version:int)->None: ...
class PaymentPort(Protocol):
    def escrow(self, deal_id:int, amount_cents:int)->str: ...
    def refund(self, refund_id:int, amount_cents:int)->str: ...
class NotificationPort(Protocol):
    def escalation(self, seller_id:int, negotiation_id:int)->None: ...
class MockAgent:
    def reply(self, negotiation_id, message): return 'Development placeholder: agent is not connected.'
class MockIngestion:
    def listing_changed(self, listing_id, version): pass
class MockPayment:
    def escrow(self, deal_id, amount_cents): return 'mock_escrowed'
    def refund(self, refund_id, amount_cents): return 'mock_refunded'
class MockNotifications:
    def escalation(self, seller_id, negotiation_id): pass
agent=MockAgent(); ingestion=MockIngestion(); payment=MockPayment(); notifications=MockNotifications()
