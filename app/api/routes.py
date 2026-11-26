from datetime import timedelta
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session
from ..database import db_session
from ..models import *
from ..schemas import *
from ..services.workflow import require, record, save, ensure
from ..integrations import ports
router=APIRouter(prefix='/api/v1')
D=Depends(db_session)

def rows(db, model, *filters): return list(db.scalars(select(model).where(*filters)))
@router.get('/dev/users',response_model=list[UserOut],tags=['Development'])
def users(db:Session=D): return rows(db,User)
@router.get('/listings',response_model=list[ListingOut],tags=['Listings'])
def listings(db:Session=D): return rows(db,Listing)
@router.get('/listings/{listing_id}',response_model=ListingOut,tags=['Listings'])
def listing(listing_id:int,db:Session=D): return require(db,Listing,listing_id)
@router.post('/seller/listings',status_code=201,response_model=ListingOut,tags=['Seller'])
def create_listing(body:ListingIn,db:Session=D):
    require(db,User,body.seller_id)
    obj=save(db,Listing(**body.model_dump())); ports.ingestion.listing_changed(obj.id,obj.version); return obj
@router.put('/seller/listings/{listing_id}/rules',response_model=RulesOut,tags=['Seller'])
def rules(listing_id:int,body:RulesIn,db:Session=D):
    require(db,Listing,listing_id)
    obj=db.get(SellerRule,listing_id)
    if obj is None: obj=SellerRule(listing_id=listing_id,**body.model_dump())
    else:
        for k,v in body.model_dump().items(): setattr(obj,k,v)
        obj.version+=1
    record(db,'rules_changed',listing_id=listing_id); return save(db,obj)
@router.get('/seller/listings/{listing_id}/rules',response_model=RulesOut,tags=['Seller'])
def get_rules(listing_id:int,db:Session=D): return require(db,SellerRule,listing_id)
@router.post('/negotiations',status_code=201,response_model=NegotiationOut,tags=['Negotiations'])
def create_negotiation(body:NegotiationIn,db:Session=D):
    require(db,User,body.buyer_id); l=require(db,Listing,body.listing_id)
    ensure(l.stock>0 and l.status=='active','Listing unavailable')
    return save(db,Negotiation(buyer_id=body.buyer_id,seller_id=l.seller_id,listing_id=l.id))
@router.get('/negotiations/{nid}',response_model=NegotiationOut,tags=['Negotiations'])
def negotiation(nid:int,db:Session=D): return require(db,Negotiation,nid)
@router.get('/negotiations/{nid}/messages',response_model=list[MessageOut],tags=['Negotiations'])
def messages(nid:int,db:Session=D):
    require(db,Negotiation,nid); return rows(db,Message,Message.negotiation_id==nid)
@router.post('/negotiations/{nid}/messages',response_model=MessageOut,tags=['Negotiations'])
def message(nid:int,body:MessageIn,db:Session=D):
    """Store the buyer's message and return a placeholder reply. No AI is connected."""
    n=require(db,Negotiation,nid); ensure(n.state not in ('completed','escalated'),'Negotiation not active')
    db.add(Message(negotiation_id=nid,author='buyer',content=body.content))
    reply=Message(negotiation_id=nid,author='agent_mock',content=ports.agent.reply(nid,body.content)); return save(db,reply)
@router.get('/negotiations/{nid}/offers',response_model=list[OfferOut],tags=['Negotiations'])
def offers(nid:int,db:Session=D):
    require(db,Negotiation,nid); return rows(db,Offer,Offer.negotiation_id==nid)
# All internal routes below are DEVELOPMENT ONLY. MCP authentication is deferred.
def new_offer(db,nid,body,bundle=False):
    n=require(db,Negotiation,nid); ensure(n.state not in ('completed','escalated','closing','finance_pending'),'Negotiation not open')
    ids=body.listing_ids or [n.listing_id]
    ensure(len(ids)==len(set(ids)) and n.listing_id in ids,'Invalid listing selection')
    ensure((len(ids)>1 if bundle else len(ids)==1),'Incorrect offer type')
    items=[require(db,Listing,i) for i in ids]
    # No reserve, scope or discount enforcement yet.
    n.state='offer_open'
    record(db,'offer_created',negotiation_id=nid,tool='create_bundle' if bundle else 'make_offer')
    return save(db,Offer(negotiation_id=nid,listing_ids=ids,price_cents=body.price_cents,listing_versions={str(l.id):l.version for l in items}))
@router.post('/internal/negotiations/{nid}/tools/make_offer',response_model=OfferOut,tags=['Internal tools (mock)'])
def make_offer(nid:int,body:OfferIn,db:Session=D): return new_offer(db,nid,body)
@router.post('/internal/negotiations/{nid}/tools/create_bundle',response_model=OfferOut,tags=['Internal tools (mock)'])
def bundle(nid:int,body:OfferIn,db:Session=D): return new_offer(db,nid,body,True)
@router.post('/internal/offers/{oid}/tools/set_shipping_terms',response_model=OfferOut,tags=['Internal tools (mock)'])
def shipping(oid:int,body:ShippingIn,db:Session=D):
    o=require(db,Offer,oid); ensure(o.status=='open','Offer not open'); o.shipping=body.shipping; return save(db,o)
@router.post('/internal/offers/{oid}/tools/create_price_hold',response_model=HoldOut,tags=['Internal tools (mock)'])
def hold(oid:int,db:Session=D):
    o=require(db,Offer,oid); ensure(o.status=='open','Offer not open'); return save(db,Hold(offer_id=oid,expires_at=now()+timedelta(minutes=15)))
@router.post('/internal/negotiations/{nid}/tools/escalate_to_seller',response_model=NegotiationOut,tags=['Internal tools (mock)'])
def escalate(nid:int,body:EscalationIn,db:Session=D):
    n=require(db,Negotiation,nid); ensure(n.state!='completed','Already completed'); n.state='escalated'; record(db,'escalation',negotiation_id=nid,issue=body.issue); ports.notifications.escalation(n.seller_id,nid); return save(db,n)
@router.post('/offers/{oid}/confirm',response_model=OfferOut,tags=['Buyer confirmation'])
def confirm(oid:int,db:Session=D):
    o=require(db,Offer,oid); n=require(db,Negotiation,o.negotiation_id)
    ensure(o.status=='open' and n.state=='offer_open','Offer cannot be confirmed')
    o.status='confirmed'; n.state='closing'; record(db,'buyer_confirmation_mock',offer_id=oid); return save(db,o)
@router.post('/internal/offers/{oid}/tools/accept_deal',response_model=DealOut,tags=['Internal tools (mock)'])
def accept(oid:int,db:Session=D):
    o=require(db,Offer,oid); n=require(db,Negotiation,o.negotiation_id)
    ensure(o.status=='confirmed' and n.state=='closing','Confirm offer first')
    # Single-deal threshold only; cumulative daily finance policy deferred.
    pending=o.price_cents>50000
    deal=Deal(offer_id=oid,price_cents=o.price_cents,status='finance_pending' if pending else 'ready_for_payment')
    n.state='finance_pending' if pending else 'payment_pending'; o.status='accepted'; return save(db,deal)
@router.get('/finance/approvals',response_model=list[DealOut],tags=['Finance'])
def approvals(db:Session=D): return rows(db,Deal,Deal.status=='finance_pending')
@router.post('/finance/approvals/{did}',response_model=DealOut,tags=['Finance'])
def approve(did:int,body:ApprovalIn,db:Session=D):
    d=require(db,Deal,did); ensure(d.status=='finance_pending','Not pending'); o=require(db,Offer,d.offer_id); n=require(db,Negotiation,o.negotiation_id)
    d.status='ready_for_payment' if body.approved else 'rejected'; n.state='payment_pending' if body.approved else 'negotiating'; return save(db,d)
@router.post('/dev/deals/{did}/pay',response_model=DealOut,tags=['Development'])
def pay(did:int,db:Session=D):
    d=require(db,Deal,did); ensure(d.status=='ready_for_payment','Deal not ready'); o=require(db,Offer,d.offer_id); n=require(db,Negotiation,o.negotiation_id)
    items=[require(db,Listing,i) for i in o.listing_ids]; ensure(all(l.stock>0 for l in items),'Out of stock')
    d.payment_status=ports.payment.escrow(d.id,d.price_cents); ensure(d.payment_status=='mock_escrowed','Mock payment failed')
    for l in items:
        l.stock-=1; l.version+=1
        if l.stock==0: l.status='sold'
    d.status='completed'; n.state='completed'; record(db,'mock_payment',deal_id=did); return save(db,d)
@router.get('/admin/events',response_model=list[EventOut],tags=['Admin'])
def events(db:Session=D): return rows(db,Event)
@router.put('/admin/kill-switch',response_model=SettingsOut,tags=['Admin'])
def pause(body:PauseIn,db:Session=D):
    obj=require(db,Settings,1); obj.agent_paused=body.paused; return save(db,obj)
@router.patch('/seller/listings/{listing_id}',response_model=ListingOut,tags=['Seller'])
def edit_listing(listing_id:int,body:ListingPatch,db:Session=D):
    l=require(db,Listing,listing_id)
    for k,v in body.model_dump(exclude_none=True).items(): setattr(l,k,v)
    l.version+=1
    l.status='active' if l.stock>0 else 'sold'
    record(db,'listing_changed',listing_id=l.id,version=l.version)
    obj=save(db,l); ports.ingestion.listing_changed(obj.id,obj.version); return obj
@router.get('/admin/kill-switch',response_model=SettingsOut,tags=['Admin'])
def pause_state(db:Session=D): return require(db,Settings,1)
