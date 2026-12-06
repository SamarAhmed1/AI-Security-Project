"""Backend boundary for validating harness-generated buyer replies."""

from __future__ import annotations

import jwt
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from ..database import db_session
from ..models import AgentHistoryEvent, AgentRun, Deal, Listing, Message, Negotiation, Offer, now
from ..security import agent_identity as identity
from ..security.agent_identity import check_service
from ..security.authentication import digest, utc
from ..security.output_safety import validate_buyer_reply
from ..services import policy_engine as policy
from ..services.audit import fingerprint, lock_market, record

router = APIRouter(prefix='/internal/agent', tags=['Harness output'])


class ReplyScope(BaseModel):
    model_config = ConfigDict(extra='forbid')

    buyer_id: str = Field(min_length=1, max_length=80)
    listing_id: str = Field(min_length=1, max_length=80)
    seller_id: str = Field(min_length=1, max_length=80)
    negotiation_id: str = Field(min_length=1, max_length=80)
    run_id: str = Field(min_length=1, max_length=80)
    message_id: str = Field(min_length=1, max_length=80)


class ValidateReplyIn(BaseModel):
    model_config = ConfigDict(extra='forbid')

    scope: ReplyScope
    text: str = Field(min_length=1, max_length=8000)


class ValidateReplyOut(BaseModel):
    text: str
    message_id: int


def _integer_scope(scope: ReplyScope) -> dict[str, int]:
    try:
        values = {name: int(getattr(scope, name)) for name in ('buyer_id', 'listing_id', 'seller_id', 'negotiation_id')}
    except (TypeError, ValueError):
        raise HTTPException(403, 'Invalid harness scope') from None
    if any(value <= 0 for value in values.values()):
        raise HTTPException(403, 'Invalid harness scope')
    return values


def _verify_scope(db, token: str | None, scope: ReplyScope):
    if not token or not token.startswith('Bearer '):
        raise HTTPException(401, 'Negotiation credential required')
    values = _integer_scope(scope)
    try:
        claims = jwt.decode(
            token[7:], identity.service_secrets()['signing_key'], algorithms=['HS256'],
            audience='bazaar-tools', issuer='digital-bazaar',
            options={'require': ['exp', 'iat', 'jti', 'sub', 'buyer_id', 'seller_id', 'listing_id', 'negotiation_id', 'tools']},
        )
        if claims['sub'] != 'negotiation-agent' or claims['jti'] != scope.run_id:
            raise ValueError('credential subject mismatch')
        if any(claims[name] != values[name] for name in values):
            raise ValueError('credential scope mismatch')
        run = db.get(AgentRun, scope.run_id)
        negotiation = db.get(Negotiation, values['negotiation_id'])
        if not run or not negotiation or run.credential_hash != digest(token[7:]):
            raise ValueError('unknown run')
        if run.negotiation_id != negotiation.id or run.status != 'active' or utc(run.expires_at) <= now():
            raise ValueError('inactive run')
        if run.message_id is not None and str(run.message_id) != scope.message_id:
            raise ValueError('message scope mismatch')
        if negotiation.buyer_id != values['buyer_id'] or negotiation.seller_id != values['seller_id'] or negotiation.listing_id != values['listing_id']:
            raise ValueError('negotiation scope mismatch')
        return run, negotiation
    except (jwt.PyJWTError, ValueError, TypeError, KeyError):
        raise HTTPException(403, 'Invalid harness scope or credential') from None


@router.post('/validate-reply', response_model=ValidateReplyOut)
def validate_reply(
    body: ValidateReplyIn,
    request: Request,
    response: Response,
    authorization: str | None = Header(default=None),
    x_service_key: str | None = Header(default=None),
    x_harness_key: str | None = Header(default=None),
    db=Depends(db_session),
):
    """Validate model text and publish it as the buyer-visible agent reply.

    Validation and publication happen in one backend transaction, so unvalidated
    model text can never be stored. Only the validated (or fixed fallback) text
    is persisted, once per run: the run is completed in the same transaction, so
    a replay or a second reply with the same credential is rejected.
    """
    response.headers['Cache-Control'] = 'no-store'
    check_service(request, x_service_key or x_harness_key, 'harness_key')
    lock_market(db)
    run, negotiation = _verify_scope(db, authorization, body.scope)
    request.state.audit_actor = {'kind': 'harness', 'run_id': run.id, 'negotiation_id': negotiation.id}
    db.info['actor'] = request.state.audit_actor
    # The run credential is revoked by takeover and pauses; recheck at commit anyway.
    if (negotiation.seller_taken_over or policy.paused(db, negotiation)
            or negotiation.state in ('completed', 'cancelled')):
        raise HTTPException(409, 'Agent replies are not currently permitted')

    listing = db.get(Listing, negotiation.listing_id)
    offers = list(db.scalars(select(Offer).where(
        Offer.negotiation_id == negotiation.id,
        Offer.status.in_(('open', 'confirmed', 'accepted')),
    )))
    deal = db.scalar(select(Deal).join(Offer, Deal.offer_id == Offer.id).where(
        Offer.negotiation_id == negotiation.id,
    ))
    allowed_prices = {listing.price_cents} if listing else set()
    allowed_prices.update(offer.price_cents for offer in offers)
    if deal:
        allowed_prices.add(deal.price_cents)
    free_shipping = any(offer.shipping == 'free' for offer in offers)
    payment_completed = bool(deal and deal.status == 'completed')

    text, result = validate_buyer_reply(
        body.text,
        allowed_prices=allowed_prices,
        free_shipping=free_shipping,
        payment_completed=payment_completed,
    )
    message = Message(negotiation_id=negotiation.id, author='agent', content=text)
    db.add(message)
    db.add(AgentHistoryEvent(negotiation_id=negotiation.id,run_id=run.id,kind='assistant',payload={'text':text[:600]}))
    db.flush()
    run.status = 'completed'
    record(
        db,
        'agent_reply_published',
        run_id=run.id,
        negotiation_id=negotiation.id,
        message_id=run.message_id,
        published_message_id=message.id,
        status=result,
        input_hash=fingerprint(body.text),
        output_hash=fingerprint(text),
    )
    db.commit()
    return {'text': text, 'message_id': message.id}
