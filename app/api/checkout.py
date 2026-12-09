"""Buyer-authorized links and callbacks for the local hosted payment demo."""
from datetime import timedelta
from os import getenv
from secrets import compare_digest
from urllib.parse import urlencode

import jwt
from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import db_session
from ..integrations import ports
from ..models import Deal, Negotiation, Offer, now
from ..security import agent_identity, authorization as access
from ..services import workflow
from ..services.audit import lock_market

router = APIRouter()
AUDIENCE = 'digital-bazaar-demo-checkout'


class CheckoutToken(BaseModel):
    token: str = Field(min_length=20, max_length=2048)


def checkout_key():
    key = getenv('CHECKOUT_SERVICE_KEY', '')
    if not key or not ports.checkout_url:
        raise HTTPException(503, 'Hosted checkout is unavailable.')
    return key


def terms(deal, buyer_id):
    return {'deal_id': deal.id, 'buyer_id': buyer_id,
            'amount_cents': deal.price_cents, 'terms_hash': deal.terms_hash}


@router.post('/deals/{did}/checkout')
def start_checkout(did: int, response: Response, user=Depends(access.buyer), db: Session = Depends(db_session)):
    access.deal(db, did, user)
    deal = workflow.require(db, Deal, did)
    workflow.ensure(deal.status == 'ready_for_payment', 'This order is not awaiting payment.')
    checkout_key()
    token = jwt.encode({**terms(deal, user.id), 'aud': AUDIENCE,
                        'exp': now() + timedelta(minutes=10)}, agent_identity.service_secrets()['confirmation_key'], algorithm='HS256')
    response.headers['Cache-Control'] = 'no-store'
    return {'url': f"{ports.checkout_url}/checkout?{urlencode({'token': token})}"}


def authorized_deal(db, token, service_key):
    key = checkout_key()
    if not service_key or not compare_digest(service_key.encode(), key.encode()):
        raise HTTPException(403, 'Checkout service authentication failed.')
    try:
        claims = jwt.decode(token, agent_identity.service_secrets()['confirmation_key'], algorithms=['HS256'], audience=AUDIENCE,
                            options={'require': ['exp', 'aud', 'deal_id', 'buyer_id', 'amount_cents', 'terms_hash']})
    except jwt.PyJWTError:
        raise HTTPException(403, 'This checkout link is invalid or expired.') from None
    deal = workflow.require(db, Deal, claims['deal_id'])
    offer = workflow.require(db, Offer, deal.offer_id)
    negotiation = workflow.require(db, Negotiation, offer.negotiation_id)
    if any(claims.get(name) != value for name, value in terms(deal, negotiation.buyer_id).items()):
        raise HTTPException(409, 'The approved checkout terms changed.')
    return deal, negotiation


@router.post('/internal/checkout/preview')
def preview(body: CheckoutToken, x_checkout_key: str | None = Header(default=None),
            db: Session = Depends(db_session)):
    deal, _ = authorized_deal(db, body.token, x_checkout_key)
    return {'deal_id': deal.id, 'amount_cents': deal.price_cents, 'status': deal.status}


@router.post('/internal/checkout/pay')
def pay(body: CheckoutToken, x_checkout_key: str | None = Header(default=None),
        db: Session = Depends(db_session)):
    lock_market(db)
    deal, negotiation = authorized_deal(db, body.token, x_checkout_key)
    if deal.status in ('awaiting_delivery', 'completed'):
        return {'deal_id': deal.id, 'status': deal.status}
    db.info['actor'] = {'kind': 'hosted_checkout', 'buyer_id': negotiation.buyer_id,
                        'negotiation_id': negotiation.id}
    deal = workflow.pay_deal(db, deal.id)
    return {'deal_id': deal.id, 'status': deal.status}
