"""Finance, administration and synthetic development operations."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..security import authorization as access
from ..database import db_session
from ..models import Event, Settings, User
from ..schemas import ApprovalIn, DealOut, EventOut, EventQuery, PageParams, PauseIn, SettingsOut, UserOut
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


@router.post('/finance/approvals/{did}', response_model=DealOut, tags=['Finance'])
def approve(did: int, body: ApprovalIn, user=Depends(access.finance), db: Session = D):
    return workflow.decide_finance(db, did, body)


@router.post('/dev/deals/{did}/pay', response_model=DealOut, tags=['Development'])
def pay(did: int, user=Depends(access.buyer), db: Session = D):
    """Simulate successful escrow and update stock. No real payment is made."""
    access.deal(db, did, user)
    return workflow.pay_deal(db, did)


@router.get('/admin/events', response_model=list[EventOut], tags=['Admin'])
def events(params: Annotated[EventQuery, Query()], user=Depends(access.admin), db: Session = D):
    """Development events only; secure append-only audit is not implemented."""
    filters = [] if params.kind is None else [Event.kind == params.kind]
    allowed = {'listing_id', 'version', 'negotiation_id', 'offer_id', 'tool', 'shipping', 'deal_id', 'approved', 'paused'}
    return [dict(id=event.id, kind=event.kind, created_at=event.created_at,
                 details={key: value for key, value in event.details.items() if key in allowed})
            for event in workflow.rows(db, Event, *filters, limit=params.limit, offset=params.offset)]


@router.put('/admin/kill-switch', response_model=SettingsOut, tags=['Admin'])
def pause(body: PauseIn, user=Depends(access.admin), db: Session = D):
    """Store the development pause flag. Tool enforcement is not implemented."""
    return workflow.set_pause_flag(db, body)


@router.get('/admin/kill-switch', response_model=SettingsOut, tags=['Admin'])
def pause_state(user=Depends(access.admin), db: Session = D):
    return workflow.require(db, Settings, 1)
