"""Business workflows; routes enforce human access and pricing policy remains deferred."""
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..integrations import ports
from ..models import Deal, Event, Hold, Listing, Message, Negotiation, Offer, Settings, User, now

OPEN_NEGOTIATION_STATES = ('qa', 'negotiating', 'offer_open')
FINANCE_THRESHOLD_CENTS = 50000


def require(db, model, key):
    item = db.get(model, key)
    if item is None:
        raise HTTPException(404, f'{model.__name__} not found')
    return item


def ensure(condition, message):
    if not condition:
        raise HTTPException(409, message)


def rows(db, model, *filters, limit=100, offset=0):
    return list(db.scalars(
        select(model).where(*filters).order_by(model.id).limit(limit).offset(offset)
    ))


def record(db, kind, **details):
    db.add(Event(kind=kind, details=details))


def save(db, item):
    db.add(item)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, 'The change conflicts with an existing record.') from None
    db.refresh(item)
    return item


def call_integration(action, *args):
    try:
        return action(*args)
    except (RuntimeError, ConnectionError, TimeoutError):
        raise HTTPException(502, 'Development integration unavailable. Try again later.') from None


def list_negotiations(db, *, buyer_id=None, seller_id=None, listing_id=None,
                      state=None, limit=100, offset=0):
    filters = []
    for column, value in ((Negotiation.buyer_id, buyer_id),
                          (Negotiation.seller_id, seller_id),
                          (Negotiation.listing_id, listing_id), (Negotiation.state, state)):
        if value is not None:
            filters.append(column == value)
    return rows(db, Negotiation, *filters, limit=limit, offset=offset)


def create_negotiation(db, body):
    require(db, User, body.buyer_id)
    listing = require(db, Listing, body.listing_id)
    ensure(listing.stock > 0 and listing.status == 'active', 'Listing unavailable')
    negotiation = Negotiation(buyer_id=body.buyer_id, seller_id=listing.seller_id,
                              listing_id=listing.id)
    db.add(negotiation)
    db.flush()
    record(db, 'negotiation_created', negotiation_id=negotiation.id)
    return save(db, negotiation)


def list_messages(db, nid, *, limit=100, offset=0):
    require(db, Negotiation, nid)
    return rows(db, Message, Message.negotiation_id == nid, limit=limit, offset=offset)


def send_message(db, nid, body):
    negotiation = require(db, Negotiation, nid)
    ensure(negotiation.state in OPEN_NEGOTIATION_STATES, 'Negotiation not open for messages')
    db.add(Message(negotiation_id=nid, author='buyer', content=body.content))
    reply = call_integration(ports.agent.reply, nid, body.content)
    return save(db, Message(negotiation_id=nid, author='agent_mock', content=reply))


def expire_holds(db, oid):
    for hold in db.scalars(select(Hold).where(Hold.offer_id == oid)):
        hold.expires_at = now()


def close_open_offers(db, nid, status):
    for offer in db.scalars(select(Offer).where(
        Offer.negotiation_id == nid, Offer.status == 'open'
    )):
        offer.status = status
        expire_holds(db, offer.id)


def cancel_negotiation(db, nid):
    negotiation = require(db, Negotiation, nid)
    ensure(negotiation.state in (*OPEN_NEGOTIATION_STATES, 'escalated'),
           'Only an unconfirmed negotiation can be cancelled')
    close_open_offers(db, nid, 'cancelled')
    negotiation.state = 'cancelled'
    record(db, 'negotiation_cancelled', negotiation_id=nid)
    return save(db, negotiation)


def list_offers(db, nid, *, limit=100, offset=0):
    require(db, Negotiation, nid)
    return rows(db, Offer, Offer.negotiation_id == nid, limit=limit, offset=offset)


def create_offer(db, nid, body, *, bundle=False):
    negotiation = require(db, Negotiation, nid)
    ensure(negotiation.state in OPEN_NEGOTIATION_STATES, 'Negotiation not open')
    ids = [negotiation.listing_id] if body.listing_ids is None else body.listing_ids
    ensure(len(ids) == len(set(ids)) and negotiation.listing_id in ids, 'Invalid listing selection')
    ensure(len(ids) > 1 if bundle else len(ids) == 1, 'Incorrect offer type')
    items = [require(db, Listing, listing_id) for listing_id in ids]
    ensure(all(item.stock > 0 and item.status == 'active' for item in items), 'Listing unavailable')
    # Reserve/discount, seller scope, quotas and stale-version enforcement remain deferred.
    close_open_offers(db, nid, 'superseded')
    negotiation.state = 'offer_open'
    offer = Offer(negotiation_id=nid, listing_ids=ids, price_cents=body.price_cents,
                  listing_versions={str(item.id): item.version for item in items})
    db.add(offer)
    db.flush()
    record(db, 'offer_created', negotiation_id=nid, offer_id=offer.id,
           tool='create_bundle' if bundle else 'make_offer')
    return save(db, offer)


def open_offer(db, oid):
    offer = require(db, Offer, oid)
    negotiation = require(db, Negotiation, offer.negotiation_id)
    ensure(offer.status == 'open' and negotiation.state == 'offer_open', 'Offer not open')
    return offer, negotiation


def set_shipping(db, oid, body):
    offer, _ = open_offer(db, oid)
    offer.shipping = body.shipping
    record(db, 'shipping_changed', offer_id=oid, shipping=body.shipping)
    return save(db, offer)


def create_hold(db, oid):
    open_offer(db, oid)
    record(db, 'price_hold_created', offer_id=oid)
    return save(db, Hold(offer_id=oid, expires_at=now() + timedelta(minutes=15)))


def list_holds(db, oid, *, limit=100, offset=0):
    require(db, Offer, oid)
    return rows(db, Hold, Hold.offer_id == oid, limit=limit, offset=offset)


def reject_offer(db, oid):
    offer, negotiation = open_offer(db, oid)
    offer.status = 'rejected'
    negotiation.state = 'negotiating'
    expire_holds(db, oid)
    record(db, 'offer_rejected', offer_id=oid)
    return save(db, offer)


def confirm_offer(db, oid):
    offer, negotiation = open_offer(db, oid)
    offer.status = 'confirmed'
    negotiation.state = 'closing'
    close_open_offers(db, negotiation.id, 'superseded')
    record(db, 'buyer_confirmation_mock', offer_id=oid)
    return save(db, offer)


def accept_deal(db, oid):
    offer = require(db, Offer, oid)
    negotiation = require(db, Negotiation, offer.negotiation_id)
    ensure(offer.status == 'confirmed' and negotiation.state == 'closing', 'Confirm offer first')
    # Single-deal threshold only; cumulative daily finance policy remains deferred.
    pending = offer.price_cents > FINANCE_THRESHOLD_CENTS
    deal = Deal(offer_id=oid, price_cents=offer.price_cents,
                status='finance_pending' if pending else 'ready_for_payment')
    negotiation.state = 'finance_pending' if pending else 'payment_pending'
    offer.status = 'accepted'
    expire_holds(db, oid)
    db.add(deal)
    db.flush()
    record(db, 'deal_created', deal_id=deal.id, offer_id=oid)
    return save(db, deal)


def list_deals(db, *, buyer_id=None, seller_id=None, status=None, limit=100, offset=0):
    query = select(Deal).join(Offer, Deal.offer_id == Offer.id).join(
        Negotiation, Offer.negotiation_id == Negotiation.id)
    for column, value in ((Negotiation.buyer_id, buyer_id),
                          (Negotiation.seller_id, seller_id), (Deal.status, status)):
        if value is not None:
            query = query.where(column == value)
    return list(db.scalars(query.order_by(Deal.id).limit(limit).offset(offset)))


def decide_finance(db, did, body):
    deal = require(db, Deal, did)
    ensure(deal.status == 'finance_pending', 'Deal not pending finance approval')
    offer = require(db, Offer, deal.offer_id)
    negotiation = require(db, Negotiation, offer.negotiation_id)
    deal.status = 'ready_for_payment' if body.approved else 'rejected'
    negotiation.state = 'payment_pending' if body.approved else 'negotiating'
    if not body.approved:
        offer.status = 'rejected'
    record(db, 'finance_decision_mock', deal_id=did, approved=body.approved)
    return save(db, deal)


def pay_deal(db, did):
    deal = require(db, Deal, did)
    ensure(deal.status == 'ready_for_payment', 'Deal not ready for payment')
    offer = require(db, Offer, deal.offer_id)
    negotiation = require(db, Negotiation, offer.negotiation_id)
    ensure(negotiation.state == 'payment_pending', 'Negotiation not ready for payment')
    items = [require(db, Listing, listing_id) for listing_id in offer.listing_ids]
    ensure(all(item.stock > 0 and item.status == 'active' for item in items), 'Listing unavailable')
    payment_status = call_integration(ports.payment.escrow, deal.id, deal.price_cents)
    ensure(payment_status == 'mock_escrowed', 'Mock payment failed')
    deal.payment_status = payment_status
    for item in items:
        item.stock -= 1
        item.version += 1
        if item.stock == 0:
            item.status = 'sold'
    deal.status = 'completed'
    negotiation.state = 'completed'
    record(db, 'mock_payment', deal_id=did)
    return save(db, deal)


def escalate(db, nid, body):
    negotiation = require(db, Negotiation, nid)
    ensure(negotiation.state in OPEN_NEGOTIATION_STATES, 'Negotiation not open for escalation')
    call_integration(ports.notifications.escalation, negotiation.seller_id, nid)
    negotiation.state = 'escalated'
    close_open_offers(db, nid, 'cancelled')
    record(db, 'escalation', negotiation_id=nid, issue=body.issue)
    return save(db, negotiation)


def set_pause_flag(db, body):
    settings = require(db, Settings, 1)
    settings.agent_paused = body.paused
    record(db, 'agent_pause_flag_changed', paused=body.paused)
    return save(db, settings)
