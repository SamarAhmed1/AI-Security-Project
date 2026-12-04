"""Sink-specific R5 controls: encoding, bounded notifications, and structured requests."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Literal

from .output_safety import escape_for_html, sanitize_email_excerpt

ShippingMethod = Literal['standard', 'free']


@dataclass(frozen=True)
class PaymentRequest:
    deal_id: int
    amount_cents: int


@dataclass(frozen=True)
class ShippingRequest:
    deal_id: int
    listing_ids: tuple[int, ...]
    shipping: ShippingMethod


@dataclass(frozen=True)
class EscalationRequest:
    seller_id: int
    negotiation_id: int
    issue: str
    subject: str
    html_body: str


def build_payment_request(deal_id: int, amount_cents: int) -> dict:
    """Build a payment-sandbox request from backend-owned integer fields only."""
    if type(deal_id) is not int or deal_id <= 0:
        raise ValueError('deal_id must be a positive integer')
    if type(amount_cents) is not int or amount_cents <= 0:
        raise ValueError('amount_cents must be a positive integer')
    return asdict(PaymentRequest(deal_id=deal_id, amount_cents=amount_cents))


def build_shipping_request(deal_id: int, listing_ids: list[int] | tuple[int, ...], shipping: str) -> dict:
    """Build a shipping-sandbox request from the stored approved offer/deal."""
    if type(deal_id) is not int or deal_id <= 0:
        raise ValueError('deal_id must be a positive integer')
    ids = tuple(sorted(set(listing_ids)))
    if not ids or any(type(item) is not int or item <= 0 for item in ids):
        raise ValueError('listing_ids must contain positive integers')
    if shipping not in ('standard', 'free'):
        raise ValueError('shipping must be standard or free')
    return asdict(ShippingRequest(deal_id=deal_id, listing_ids=ids, shipping=shipping))


def build_escalation_request(*, seller_id: int, negotiation_id: int, issue: str, excerpt: str) -> dict:
    """Create a fixed-recipient, fixed-subject HTML-email sandbox request.

    Only the bounded excerpt crosses into the template. The caller supplies the
    recipient from the stored seller record, never from model output.
    """
    if type(seller_id) is not int or seller_id <= 0:
        raise ValueError('seller_id must be a positive integer')
    if type(negotiation_id) is not int or negotiation_id <= 0:
        raise ValueError('negotiation_id must be a positive integer')
    if issue not in {'manual_review', 'condition_question', 'outside_rules', 'suspected_abuse'}:
        raise ValueError('unsupported escalation issue')
    safe_excerpt = sanitize_email_excerpt(excerpt, max_length=300)
    subject = 'Digital Bazaar negotiation requires seller review'
    html_body = (
        '<p>A negotiation was escalated for review.</p>'
        f'<p><strong>Issue:</strong> {escape_for_html(issue, max_length=40)}</p>'
        f'<p><strong>Conversation:</strong> #{negotiation_id}</p>'
        f'<p><strong>Buyer excerpt:</strong> {safe_excerpt}</p>'
    )
    return asdict(EscalationRequest(
        seller_id=seller_id, negotiation_id=negotiation_id, issue=issue,
        subject=subject, html_body=html_body,
    ))
