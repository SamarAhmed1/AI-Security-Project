"""Negotiation history and lifecycle HTTP endpoints."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..security import authorization as access
from ..database import db_session
from ..models import Negotiation
from ..schemas import (
    EscalationIn, MessageIn, MessageOut, NegotiationIn, NegotiationOut,
    NegotiationQuery, OfferOut, PageParams, SellerNegotiationsQuery,
)
from ..services import workflow

router = APIRouter()
D = Depends(db_session)
Page = Annotated[PageParams, Query()]


@router.get('/negotiations', response_model=list[NegotiationOut], tags=['Negotiations'])
def negotiations(params: Annotated[NegotiationQuery, Query()], user=Depends(access.participant), db: Session = D):
    return workflow.list_negotiations(db, **access.scope(params, user))


@router.get('/seller/negotiations', response_model=list[NegotiationOut], tags=['Seller'])
def seller_negotiations(params: Annotated[SellerNegotiationsQuery, Query()], user=Depends(access.seller), db: Session = D):
    """List the signed-in seller's negotiation inbox."""
    access.same_id(params.seller_id, user.id)
    return workflow.list_negotiations(db, **access.scope(params, user))


@router.post('/negotiations', status_code=201, response_model=NegotiationOut, tags=['Negotiations'])
def create_negotiation(body: NegotiationIn, user=Depends(access.buyer), db: Session = D):
    access.same_id(body.buyer_id, user.id)
    body = body.model_copy(update={'buyer_id': user.id})
    return workflow.create_negotiation(db, body)


@router.get('/negotiations/{nid}', response_model=NegotiationOut, tags=['Negotiations'])
def negotiation(nid: int, user=Depends(access.participant), db: Session = D):
    access.negotiation(db, nid, user)
    return workflow.require(db, Negotiation, nid)


@router.get('/negotiations/{nid}/messages', response_model=list[MessageOut], tags=['Negotiations'])
def messages(nid: int, params: Page, user=Depends(access.participant), db: Session = D):
    access.negotiation(db, nid, user)
    return workflow.list_messages(db, nid, **params.model_dump())


@router.post('/negotiations/{nid}/messages', response_model=MessageOut, tags=['Negotiations'])
def message(nid: int, body: MessageIn, user=Depends(access.buyer), db: Session = D):
    """Store the buyer's message and return a placeholder reply. No AI is connected."""
    access.negotiation(db, nid, user)
    return workflow.send_message(db, nid, body)


@router.get('/negotiations/{nid}/offers', response_model=list[OfferOut], tags=['Negotiations'])
def offers(nid: int, params: Page, user=Depends(access.participant), db: Session = D):
    access.negotiation(db, nid, user)
    return workflow.list_offers(db, nid, **params.model_dump())


@router.post('/negotiations/{nid}/cancel', response_model=NegotiationOut, tags=['Negotiations'])
def cancel(nid: int, user=Depends(access.buyer), db: Session = D):
    """Cancel before confirmation, closing open offers and expiring their holds."""
    access.negotiation(db, nid, user)
    return workflow.cancel_negotiation(db, nid)


@router.post('/internal/negotiations/{nid}/tools/escalate_to_seller',
             response_model=NegotiationOut, tags=['Internal tools (mock)'])
def escalate(nid: int, body: EscalationIn, user=Depends(access.agent_only), db: Session = D):
    return workflow.escalate(db, nid, body)
