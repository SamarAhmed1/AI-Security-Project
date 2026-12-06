"""Negotiation history and lifecycle HTTP endpoints."""
import base64
import binascii
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..security import authorization as access
from ..services.transactions import atomic, command_key, write_context
from ..database import db_session
from ..models import IdempotencyRecord, Negotiation
from ..rag import images
from ..schemas import (
    BuyerImageIn, BuyerImageOut,
    EscalationIn, MessageIn, MessageOut, NegotiationIn, NegotiationOut,
    NegotiationQuery, OfferOut, PageParams, SellerNegotiationsQuery,
    OfferIn, ProposalIn, ProposalOut, ApprovalIn, MessageQuery,
)
from ..services import workflow, agent_tools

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


@router.post('/negotiations', status_code=201, response_model=NegotiationOut, tags=['Negotiations'], dependencies=[Depends(write_context)])
@atomic(NegotiationOut)
def create_negotiation(body: NegotiationIn, user=Depends(access.buyer), db: Session = D):
    access.same_id(body.buyer_id, user.id)
    body = body.model_copy(update={'buyer_id': user.id})
    return workflow.create_negotiation(db, body)


@router.get('/negotiations/{nid}', response_model=NegotiationOut, tags=['Negotiations'])
def negotiation(nid: int, user=Depends(access.participant), db: Session = D):
    access.negotiation(db, nid, user)
    return workflow.require(db, Negotiation, nid)


@router.get('/negotiations/{nid}/messages', response_model=list[MessageOut], tags=['Negotiations'])
def messages(nid: int, params: Annotated[MessageQuery, Query()], user=Depends(access.participant), db: Session = D):
    access.negotiation(db, nid, user)
    return workflow.list_messages(db, nid, **params.model_dump())


@router.post('/negotiations/{nid}/messages', response_model=MessageOut, tags=['Negotiations'], dependencies=[Depends(write_context)])
@atomic(MessageOut)
def message(nid: int, body: MessageIn, user=Depends(access.buyer), db: Session = D):
    """Store the buyer's message and return a placeholder reply. No AI is connected."""
    access.negotiation(db, nid, user)
    return workflow.send_message(db, nid, body)


def prepared_image(nid: int, body: BuyerImageIn, user=Depends(access.buyer), db: Session = D):
    """Authorize, validate and reserve quota before describing the image without a lock.

    The vision and extractor calls can take seconds; holding the lock for them would
    stall every other negotiation. Inference attempts are reserved under a short lock before model calls;
    storage rechecks conversation state and capacity under the lock."""
    access.negotiation(db, nid, user)
    # Let atomic replay or reject the cached command without repeating model work.
    if db.get(IdempotencyRecord, command_key(db, user)) is not None:
        return {}
    try:
        raw = base64.b64decode(body.data_base64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(422, 'Image data is not valid base64') from None
    try:
        from ..rag.vision import sniff
        if sniff(raw) != body.mime:
            raise ValueError('The file content does not match the declared image type')
        workflow.reserve_buyer_image(db, nid, user.id)
        return images.prepare(raw, body.mime)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


@router.post('/negotiations/{nid}/images', response_model=BuyerImageOut, tags=['Negotiations'],
             dependencies=[Depends(write_context)])
@atomic(BuyerImageOut)
def upload_image(nid: int, prepared: dict = Depends(prepared_image), user=Depends(access.buyer), db: Session = D):
    """Attach a JPEG, PNG or WebP (at most 5 MB, base64) to the buyer's conversation.

    The agent never sees the image: a tool-less vision model describes it and C-32 screening
    reduces that to facts. Anything that fails a step is stored as `quarantined` (E-02)."""
    access.negotiation(db, nid, user)
    return workflow.store_buyer_image(db, nid, user.id, prepared)


@router.get('/negotiations/{nid}/images', response_model=list[BuyerImageOut], tags=['Negotiations'])
def list_images(nid: int, params: Page, user=Depends(access.participant), db: Session = D):
    """Upload receipts for this conversation (no image data, descriptions or facts)."""
    access.negotiation(db, nid, user)
    return workflow.list_buyer_images(db, nid, **params.model_dump())


@router.get('/negotiations/{nid}/offers', response_model=list[OfferOut], tags=['Negotiations'])
def offers(nid: int, params: Page, user=Depends(access.participant), db: Session = D):
    access.negotiation(db, nid, user)
    return workflow.list_offers(db, nid, **params.model_dump())


@router.post('/negotiations/{nid}/begin',response_model=NegotiationOut,tags=['Negotiations'],dependencies=[Depends(write_context)])
@atomic(NegotiationOut)
def begin(nid: int,user=Depends(access.buyer),db: Session=D):
    """Explicit buyer consent to leave Q&A and start price negotiation."""
    access.negotiation(db,nid,user)
    return workflow.begin_negotiating(db,nid)


@router.post('/negotiations/{nid}/cancel', response_model=NegotiationOut, tags=['Negotiations'], dependencies=[Depends(write_context)])
@atomic(NegotiationOut)
def cancel(nid: int, user=Depends(access.buyer), db: Session = D):
    """Cancel before confirmation, closing open offers and expiring their holds."""
    access.negotiation(db, nid, user)
    return workflow.cancel_negotiation(db, nid)


@router.post('/internal/negotiations/{nid}/tools/escalate_to_seller',
             response_model=NegotiationOut, tags=['Internal tools (mock)'])
def escalate(nid: int, body: EscalationIn, user=Depends(access.agent_only), db: Session = D):
    return agent_tools.execute(db,user,'escalate_to_seller',body,NegotiationOut,lambda: workflow.escalate(db,nid,body))


@router.post('/internal/negotiations/{nid}/tools/update_listing',response_model=ProposalOut,tags=['Agent tools'])
def propose(nid: int,body: ProposalIn,user=Depends(access.agent_only),db: Session=D):
    return agent_tools.execute(db,user,'update_listing',body,ProposalOut,lambda: workflow.propose_listing(db,nid,body))


@router.post('/seller/negotiations/{nid}/takeover',response_model=NegotiationOut,tags=['Seller'],dependencies=[Depends(write_context)])
@atomic(NegotiationOut)
def takeover(nid: int,user=Depends(access.seller),db: Session=D):
    access.negotiation(db,nid,user)
    return workflow.takeover(db,nid)


@router.post('/seller/negotiations/{nid}/messages',response_model=MessageOut,tags=['Seller'],dependencies=[Depends(write_context)])
@atomic(MessageOut)
def seller_message(nid: int,body: MessageIn,user=Depends(access.seller),db: Session=D):
    access.negotiation(db,nid,user)
    return workflow.seller_message(db,nid,body)


@router.post('/seller/negotiations/{nid}/offers',response_model=OfferOut,tags=['Seller'],dependencies=[Depends(write_context)])
@atomic(OfferOut)
def seller_offer(nid: int,body: OfferIn,user=Depends(access.seller_writer),db: Session=D):
    negotiation=access.negotiation(db,nid,user)
    workflow.ensure(negotiation.seller_taken_over,'Take over the negotiation first')
    return workflow.create_offer(db,nid,body,bundle=bool(body.listing_ids and len(body.listing_ids)>1))


@router.get('/seller/listing-proposals',response_model=list[ProposalOut],tags=['Seller'])
def proposals(params: Page,user=Depends(access.seller),db: Session=D):
    from sqlalchemy import select
    from ..models import Listing,ListingProposal
    return list(db.scalars(select(ListingProposal).join(Listing,ListingProposal.listing_id==Listing.id)
                           .where(Listing.seller_id==user.id).order_by(ListingProposal.id).limit(params.limit).offset(params.offset)))


@router.post('/seller/listing-proposals/{pid}',response_model=ProposalOut,tags=['Seller'],dependencies=[Depends(write_context)])
@atomic(ProposalOut)
def proposal_decision(pid: int,body: ApprovalIn,user=Depends(access.seller_writer),db: Session=D):
    from ..models import ListingProposal
    proposal=workflow.require(db,ListingProposal,pid)
    access.listing(db,proposal.listing_id,user)
    return workflow.decide_proposal(db,pid,body)
