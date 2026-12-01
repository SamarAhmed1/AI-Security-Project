"""Offer/deal endpoints; agent tools reject humans pending phase 4 service identity."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..security import authorization as access
from ..database import db_session
from ..models import Deal, Offer
from ..schemas import DealOut, DealQuery, HoldOut, OfferIn, OfferOut, PageParams, ShippingIn
from ..services import workflow

router = APIRouter()
D = Depends(db_session)


@router.get('/offers/{oid}', response_model=OfferOut, tags=['Offers and deals'])
def offer(oid: int, user=Depends(access.participant), db: Session = D):
    access.offer(db, oid, user)
    return workflow.require(db, Offer, oid)


@router.post('/internal/negotiations/{nid}/tools/make_offer',
             response_model=OfferOut, tags=['Internal tools (mock)'])
def make_offer(nid: int, body: OfferIn, user=Depends(access.agent_only), db: Session = D):
    """Create the current offer; any earlier open offer becomes superseded."""
    return workflow.create_offer(db, nid, body)


@router.post('/internal/negotiations/{nid}/tools/create_bundle',
             response_model=OfferOut, tags=['Internal tools (mock)'])
def bundle(nid: int, body: OfferIn, user=Depends(access.agent_only), db: Session = D):
    return workflow.create_offer(db, nid, body, bundle=True)


@router.post('/internal/offers/{oid}/tools/set_shipping_terms',
             response_model=OfferOut, tags=['Internal tools (mock)'])
def shipping(oid: int, body: ShippingIn, user=Depends(access.agent_only), db: Session = D):
    return workflow.set_shipping(db, oid, body)


@router.post('/internal/offers/{oid}/tools/create_price_hold',
             response_model=HoldOut, tags=['Internal tools (mock)'])
def hold(oid: int, user=Depends(access.agent_only), db: Session = D):
    """Record a 15-minute development hold. Inventory reservation is deferred."""
    return workflow.create_hold(db, oid)


@router.get('/offers/{oid}/holds', response_model=list[HoldOut], tags=['Offers and deals'])
def holds(oid: int, params: Annotated[PageParams, Query()], user=Depends(access.participant), db: Session = D):
    access.offer(db, oid, user)
    return workflow.list_holds(db, oid, **params.model_dump())


@router.post('/offers/{oid}/reject', response_model=OfferOut, tags=['Offers and deals'])
def reject(oid: int, user=Depends(access.buyer), db: Session = D):
    access.offer(db, oid, user)
    return workflow.reject_offer(db, oid)


@router.post('/offers/{oid}/confirm', response_model=OfferOut, tags=['Buyer confirmation'])
def confirm(oid: int, user=Depends(access.buyer), db: Session = D):
    """Simulate buyer confirmation. Signed confirmation tokens are later work."""
    access.offer(db, oid, user)
    return workflow.confirm_offer(db, oid)


@router.post('/internal/offers/{oid}/tools/accept_deal',
             response_model=DealOut, tags=['Internal tools (mock)'])
def accept(oid: int, user=Depends(access.agent_only), db: Session = D):
    return workflow.accept_deal(db, oid)


@router.get('/deals', response_model=list[DealOut], tags=['Offers and deals'])
def deals(params: Annotated[DealQuery, Query()], user=Depends(access.deal_reader), db: Session = D):
    return workflow.list_deals(db, **(params.model_dump() if user.role == 'finance' else access.scope(params, user)))


@router.get('/deals/{did}', response_model=DealOut, tags=['Offers and deals'])
def deal(did: int, user=Depends(access.deal_reader), db: Session = D):
    access.deal(db, did, user)
    return workflow.require(db, Deal, did)
