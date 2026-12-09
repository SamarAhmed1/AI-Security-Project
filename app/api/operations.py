"""Finance, administration and synthetic development operations."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..security import authorization as access
from ..integrations import ports
from ..services.transactions import atomic, write_context
from ..database import db_session
from ..models import Event, Settings, User
from ..schemas import ApprovalIn, DealOut, EventOut, EventQuery, PageParams, PauseIn, SettingsOut, UserOut
from ..schemas import HoldOut,RefundOut
from ..models import Refund
from ..services.audit import verify
from ..services import workflow

router = APIRouter()
D = Depends(db_session)
Page = Annotated[PageParams, Query()]


@router.get('/dev/users', response_model=list[UserOut], tags=['Development'])
def users(params: Page, user=Depends(access.admin), db: Session = D):
    return workflow.rows(db, User, **params.model_dump())


@router.get('/finance/approvals', response_model=list[DealOut], tags=['Finance'])
def approvals(params: Page, user=Depends(access.finance), db: Session = D):
    return workflow.list_deals(db, status='finance_pending', **params.model_dump())


@router.post('/finance/approvals/{did}', response_model=DealOut, tags=['Finance'], dependencies=[Depends(write_context)])
@atomic(DealOut)
def approve(did: int, body: ApprovalIn, user=Depends(access.finance), db: Session = D):
    return workflow.decide_finance(db, did, body)


@router.post('/dev/deals/{did}/pay', response_model=DealOut, tags=['Development'], dependencies=[Depends(write_context)])
@atomic(DealOut)
def pay(did: int, user=Depends(access.buyer), db: Session = D):
    """Simulate successful escrow and update stock. No real payment is made."""
    access.deal(db, did, user)
    workflow.ensure(not ports.checkout_url, 'Continue through the hosted checkout page.')
    return workflow.pay_deal(db, did)


@router.get('/admin/events', response_model=list[EventOut], tags=['Admin'])
def events(params: Annotated[EventQuery, Query()], user=Depends(access.admin), db: Session = D):
    """Redacted audit entries with chain hashes; private rules are never returned."""
    filters = [] if params.kind is None else [Event.kind == params.kind]
    if params.alerts:
        filters.append(Event.details['alert'].as_boolean().is_(True))
    allowed = {'listing_id','version','negotiation_id','offer_id','tool','shipping','deal_id','approved','paused',
               'argument_hash','terms_hash','actor','run_id','status','scope','target_id','operation','table',
               'before_hash','after_hash','hold_id','proposal_id','refund_id','path','user_id','trigger',
               'message_id','credential_hash','context_hash','policy_version','result_hash','alert',
               'step','decision','reason','arguments','price_basis','extractor','extraction_status',
               'call_id','elapsed_ms','rejected_count','action','buyer_id','seller_id',
               'image_id','image_ids','sha256','mime','size_bytes','flags','vision_model','facts_hash','dropped_fields','model'}
    order = Event.id.desc() if params.alerts else Event.id
    records = db.scalars(select(Event).where(*filters).order_by(order).limit(params.limit).offset(params.offset))
    return [dict(id=event.id, kind=event.kind, created_at=event.created_at,previous_hash=event.previous_hash,entry_hash=event.entry_hash,
                 details={key: value for key, value in event.details.items() if key in allowed})
            for event in records]


@router.put('/admin/kill-switch', response_model=SettingsOut, tags=['Admin'], dependencies=[Depends(write_context)])
@atomic(SettingsOut)
def pause(body: PauseIn, user=Depends(access.admin), db: Session = D):
    """Pause agent scopes and permanently revoke affected live credentials."""
    return workflow.set_pause_flag(db, body)


@router.get('/admin/kill-switch', response_model=SettingsOut, tags=['Admin'])
def pause_state(user=Depends(access.admin), db: Session = D):
    return workflow.pause_state(db)


@router.get('/admin/audit/verify',tags=['Admin'])
def verify_audit(user=Depends(access.admin),db: Session=D):
    return verify(db)


@router.post('/admin/holds/{hid}/revoke',response_model=HoldOut,tags=['Admin'],dependencies=[Depends(write_context)])
@atomic(HoldOut)
def revoke_hold(hid: int,user=Depends(access.admin),db: Session=D):
    return workflow.revoke_hold(db,hid)


@router.get('/finance/refunds',response_model=list[RefundOut],tags=['Finance'])
def refunds(params: Page,user=Depends(access.finance),db: Session=D):
    return workflow.rows(db,Refund,Refund.status=='finance_pending',**params.model_dump())


@router.post('/finance/refunds/{rid}',response_model=RefundOut,tags=['Finance'],dependencies=[Depends(write_context)])
@atomic(RefundOut)
def refund_decision(rid: int,body: ApprovalIn,user=Depends(access.finance),db: Session=D):
    return workflow.decide_refund(db,rid,body)
