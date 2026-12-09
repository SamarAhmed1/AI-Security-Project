"""Public listing and seller routes, plus assembly of the versioned API."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..security import authorization as access
from ..services.transactions import atomic, write_context
from ..database import db_session
from ..models import Listing, SellerRule
from ..schemas import (
    ListingIn, ListingOut, ListingPatch, ListingQuery, RulesIn, RulesOut,
    SellerListingsQuery,
)
from ..services import marketplace
from ..services.workflow import require
from .listing_images import router as listing_image_router
from .negotiations import router as negotiation_router
from .offers import router as offer_router
from .checkout import router as checkout_router
from .operations import router as operations_router
from .agent import router as agent_router
from .agent_output import router as agent_output_router
from .harness_bridge import router as harness_bridge_router

router = APIRouter(prefix='/api/v1')
D = Depends(db_session)


@router.get('/listings', response_model=list[ListingOut], tags=['Listings'])
def listings(params: Annotated[ListingQuery, Query()], db: Session = D):
    """Browse, search or filter listings. All list results use ascending IDs."""
    return marketplace.list_listings(db, **params.model_dump())


@router.get('/listings/{listing_id}', response_model=ListingOut, tags=['Listings'])
def listing(listing_id: int, db: Session = D):
    return require(db, Listing, listing_id)


@router.get('/seller/listings', response_model=list[ListingOut], tags=['Seller'])
def seller_listings(params: Annotated[SellerListingsQuery, Query()], user=Depends(access.seller), db: Session = D):
    """List the signed-in seller's listings."""
    access.same_id(params.seller_id, user.id)
    return marketplace.list_listings(db, **params.model_dump())


@router.post('/seller/listings', status_code=201, response_model=ListingOut, tags=['Seller'], dependencies=[Depends(write_context)])
@atomic(ListingOut)
def create_listing(body: ListingIn, user=Depends(access.seller_writer), db: Session = D):
    access.same_id(body.seller_id, user.id)
    body = body.model_copy(update={'seller_id': user.id})
    return marketplace.create_listing(db, body)


@router.patch('/seller/listings/{listing_id}', response_model=ListingOut, tags=['Seller'], dependencies=[Depends(write_context)])
@atomic(ListingOut)
def edit_listing(listing_id: int, body: ListingPatch, user=Depends(access.seller_writer), db: Session = D):
    """Update stock/content or archive a listing; changes increment its version."""
    access.listing(db, listing_id, user)
    return marketplace.edit_listing(db, listing_id, body)


@router.put('/seller/listings/{listing_id}/rules', response_model=RulesOut, tags=['Seller'], dependencies=[Depends(write_context)])
@atomic(RulesOut)
def rules(listing_id: int, body: RulesIn, user=Depends(access.seller_writer), db: Session = D):
    access.listing(db, listing_id, user)
    return marketplace.set_rules(db, listing_id, body)


@router.get('/seller/listings/{listing_id}/rules', response_model=RulesOut, tags=['Seller'])
def get_rules(listing_id: int, user=Depends(access.seller), db: Session = D):
    access.listing(db, listing_id, user)
    return require(db, SellerRule, listing_id)


router.include_router(listing_image_router)
router.include_router(negotiation_router)
router.include_router(offer_router)
router.include_router(checkout_router)
router.include_router(operations_router)

router.include_router(agent_router)
router.include_router(agent_output_router)
router.include_router(harness_bridge_router)
