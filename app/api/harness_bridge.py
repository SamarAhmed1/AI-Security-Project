"""Harness ↔ backend bridge (TB3 Crossing 2).

The agent harness (digital_bazaar_harness/service.py, BackendHTTP) calls these
endpoints during a run. validate-reply lives in agent_output.py.

Every call needs BOTH the harness service key and the run's signed negotiation
credential, and the scope in the body must match that credential (same check
as validate-reply). The IDs therefore come from the credential, never from the
model or the browser.
"""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, select, text

from ..database import db_session
from ..models import AgentHistoryEvent, AgentRun, SellerImage, Listing, Message, SecurityNotice, SellerRule, Settings
from ..rag.context import build_reference
from ..rag.images import agent_descriptions
from ..security.agent_identity import TOOLS_BY_STATE, check_service
from ..services import policy_engine as policy
from ..services.audit import fingerprint, lock_market, record
from .agent_output import ReplyScope, _verify_scope

router = APIRouter(prefix='/internal/agent', tags=['Harness bridge'])

# Backend negotiation state -> harness step name (harness.STEPS).
STEP_FOR_STATE = {
    'qa': 'qa',
    'negotiating': 'negotiating',
    'offer_open': 'approved_offer_open',
    'closing': 'closing',
    'escalated': 'escalate_only',
}
TOOL_NAMES = {tool for tools in TOOLS_BY_STATE.values() for tool in tools}
RECEIPT_STATUSES = {'approved', 'rejected', 'pending_approval', 'completed', 'escalated', 'error'}
HISTORY_LIMIT = 80
OPEN_STATES = tuple(STEP_FOR_STATE)


class ScopeOnly(BaseModel):
    model_config = ConfigDict(extra='forbid')
    scope: ReplyScope


class ContextIn(ScopeOnly):
    buyer_message: str = Field(min_length=1, max_length=2000)


class Receipt(BaseModel):
    model_config = ConfigDict(extra='forbid')
    status: str
    offer_id: str | None = Field(default=None, max_length=80, pattern=r'^[A-Za-z0-9_-]+$')
    deal_id: str | None = Field(default=None, max_length=80, pattern=r'^[A-Za-z0-9_-]+$')
    hold_id: str | None = Field(default=None, max_length=80, pattern=r'^[A-Za-z0-9_-]+$')
    price_cents: int | None = Field(default=None, ge=1, le=100_000_000)
    shipping: Literal['standard','free'] | None = None

    @field_validator('status')
    @classmethod
    def known_status(cls, value):
        if value not in RECEIPT_STATUSES:
            raise ValueError('unknown receipt status')
        return value


class HistoryEvent(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['buyer', 'action']
    text: str | None = Field(default=None, min_length=1, max_length=2000)
    tool: str | None = Field(default=None, max_length=40)
    receipt: Receipt | None = None

    def payload(self):
        if self.kind == 'buyer':
            if self.text is None or self.tool is not None or self.receipt is not None:
                raise HTTPException(422, 'Invalid buyer history event')
            return {'text': self.text}
        if self.text is not None or self.receipt is None or (self.tool not in TOOL_NAMES and self.tool != 'unknown'):
            raise HTTPException(422, 'Invalid action history event')
        return {'tool': self.tool, 'receipt': self.receipt.model_dump(exclude_none=True)}


class AppendIn(ScopeOnly):
    events: list[HistoryEvent] = Field(min_length=1, max_length=8)


class AuditEvent(BaseModel):
    model_config = ConfigDict(extra='ignore')
    call_id: str = Field(min_length=1, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')
    tool: str | None = Field(default=None, max_length=40)
    status: str = Field(min_length=1, max_length=40, pattern=r'^[a-z_]+$')
    reason: str | None = Field(default=None, max_length=40, pattern=r'^[a-z_]+$')
    manifest: dict | None = None
    elapsed_ms: int | None = Field(default=None, ge=0, le=3600000)
    model: str | None = Field(default=None, max_length=120, pattern=r'^[A-Za-z0-9_.:/-]+$')


class AuditIn(ScopeOnly):
    event: AuditEvent


def harness(request: Request, authorization, x_service_key, x_harness_key, db, scope):
    """Service key + signed run credential + matching scope; returns (run, negotiation)."""
    check_service(request, x_service_key or x_harness_key, 'harness_key')
    run, negotiation = _verify_scope(db, authorization, scope)
    actor = {'kind': 'harness', 'run_id': run.id, 'negotiation_id': negotiation.id}
    request.state.audit_actor = actor
    db.info['actor'] = actor
    return run, negotiation


def enabled(db, run, negotiation):
    return (negotiation.state in OPEN_STATES and not negotiation.seller_taken_over
            and not policy.paused(db, negotiation) and run.status == 'active')


@router.post('/authorize')
def authorize(body: ScopeOnly, request: Request, response: Response, db=Depends(db_session),
              authorization: str | None = Header(default=None), x_service_key: str | None = Header(default=None),
              x_harness_key: str | None = Header(default=None)):
    """Current step and the tools allowed right now (rechecked before every model call and tool call)."""
    response.headers['Cache-Control'] = 'no-store'
    run, negotiation = harness(request, authorization, x_service_key, x_harness_key, db, body.scope)
    if not enabled(db, run, negotiation):
        return {'enabled': False, 'step': None, 'allowed_tools': []}
    allowed = [tool for tool in run.allowed_tools if tool in TOOLS_BY_STATE.get(negotiation.state, ())]
    if not policy.escalation_permitted(db,run,negotiation):
        allowed=[tool for tool in allowed if tool!='escalate_to_seller']
    return {'enabled': True, 'step': STEP_FOR_STATE[negotiation.state], 'allowed_tools': allowed}


@router.post('/history')
def history(body: ScopeOnly, request: Request, response: Response, db=Depends(db_session),
            authorization: str | None = Header(default=None), x_service_key: str | None = Header(default=None),
            x_harness_key: str | None = Header(default=None)):
    response.headers['Cache-Control'] = 'no-store'
    run, negotiation = harness(request, authorization, x_service_key, x_harness_key, db, body.scope)
    rows = list(db.scalars(select(AgentHistoryEvent).where(AgentHistoryEvent.negotiation_id == negotiation.id)
                           .order_by(AgentHistoryEvent.id.desc()).limit(HISTORY_LIMIT)))
    return {'events': [{'kind': row.kind, **row.payload} for row in reversed(rows)]}


@router.post('/history/append')
def append_history(body: AppendIn, request: Request, response: Response, db=Depends(db_session),
                   authorization: str | None = Header(default=None), x_service_key: str | None = Header(default=None),
                   x_harness_key: str | None = Header(default=None)):
    response.headers['Cache-Control'] = 'no-store'
    lock_market(db)
    run, negotiation = harness(request, authorization, x_service_key, x_harness_key, db, body.scope)
    for event in body.events:
        db.add(AgentHistoryEvent(negotiation_id=negotiation.id, run_id=run.id, kind=event.kind, payload=event.payload()))
    db.flush()
    # Keep only the newest HISTORY_LIMIT events per negotiation (M1: limited memory).
    keep = select(AgentHistoryEvent.id).where(AgentHistoryEvent.negotiation_id == negotiation.id) \
        .order_by(AgentHistoryEvent.id.desc()).limit(HISTORY_LIMIT)
    db.execute(delete(AgentHistoryEvent).where(AgentHistoryEvent.negotiation_id == negotiation.id,
                                               AgentHistoryEvent.id.not_in(keep.scalar_subquery())))
    db.commit()
    return {}


@router.post('/context')
def context(body: ContextIn, request: Request, response: Response, db=Depends(db_session),
            authorization: str | None = Header(default=None), x_service_key: str | None = Header(default=None),
            x_harness_key: str | None = Header(default=None)):
    """Projected, scoped and quarantined reference data for one model call (C-35, C-31, C-32, C-04)."""
    response.headers['Cache-Control'] = 'no-store'
    lock_market(db)
    run, negotiation = harness(request, authorization, x_service_key, x_harness_key, db, body.scope)
    # Explicit projection through listing_public: never reserves or raw seller rules.
    rows = db.execute(text("SELECT id,title,description,faq,price_cents,stock,status FROM listing_public "
                           "WHERE seller_id=:seller AND (id=:listing OR status='active') ORDER BY id LIMIT 30"),
                      {'seller': negotiation.seller_id, 'listing': negotiation.listing_id}).mappings()
    # Seller-authored titles are not a shortcut around the C-32 reference path.
    projected = [{'id': str(row['id']), 'price_cents': row['price_cents'],
                  'in_stock': row['stock'] > 0} for row in rows]
    current = next((row for row in projected if row['id'] == str(negotiation.listing_id)), None)
    others = [row for row in projected if row['id'] != str(negotiation.listing_id)]
    # Policy *decisions* only (C-04): the next counter the backend would approve, never the reserve.
    item = db.get(Listing, negotiation.listing_id)
    rule = db.get(SellerRule, item.id) if item else None
    # Snapshot once under the market lock. Rejected attempts still consume the live
    # budget, but cannot lower this run's buyer-price eligibility threshold.
    if run.served_verdicts is None:
        run.served_verdicts = policy.budget(db, negotiation).verdicts
    verdicts = run.served_verdicts
    next_counter = policy.next_counter(item, rule, verdicts) if item and rule else None
    # The buyer's own price, parsed from the stored message that queued this run, when it
    # already meets the next counter: accepting it is optional; holding/countering may be chosen.
    accept = policy.run_accepted_bid(db, {'kind': 'agent', 'run_id': run.id}, negotiation)
    message = db.get(Message,run.message_id) if run.message_id else None
    stored_buyer_text = (message.content if message is not None and message.author=='buyer'
                        and message.negotiation_id==negotiation.id else None)
    review_requested = policy.seller_review_request(stored_buyer_text)
    pricing_requires_begin = False  # send_message enters negotiation before queuing a clear bid
    decisions = {'pricing_requires_begin': pricing_requires_begin,
                 'seller_review_requested': review_requested,
                 'bargaining_request': policy.price_only_request(stored_buyer_text),
                 'next_counter_cents': next_counter, 'accept_buyer_price_cents': accept,
                 'free_shipping_allowed': bool(rule and rule.free_shipping)}
    decisions.update(policy.run_offer_choices(db, {'kind': 'agent', 'run_id': run.id}, negotiation))
    from ..services.negotiation_options import offer_options
    decisions.update(offer_options(db,negotiation,run))
    retrieval = build_reference(db, listing_id=negotiation.listing_id, seller_id=negotiation.seller_id,
                                buyer_message=body.buyer_message, negotiation_id=negotiation.id)
    # E-02: the current listing's seller photos, as screened facts only (never bytes or raw descriptions).
    recent_images = [] if item is None or item.status == 'archived' or db.get(Settings, 1).retrieval_paused else db.scalars(select(SellerImage).where(SellerImage.listing_id == negotiation.listing_id,
                                                        SellerImage.seller_id == negotiation.seller_id,
                                                        SellerImage.listing_version == item.photo_revision,
                                                        SellerImage.status == 'ok')
                               .order_by(SellerImage.id.desc()).limit(3)).all()
    image_descriptions = agent_descriptions(reversed(recent_images))
    manifest = {**retrieval['manifest'], 'run_id': run.id, 'listing_version': item.version if item else None,
                'listing_ids': [row['id'] for row in projected],
                'seller_images': [{'image_id': image.id, 'facts_hash': image.facts_hash} for image in recent_images
                                 if any(d['image_id'] == image.id for d in image_descriptions)]}
    out = {'listing_public': current, 'other_listings': others,
           'extracted_reference': retrieval['extracted_reference'],
           'policy_decisions': decisions, 'seller_image_descriptions': image_descriptions, 'manifest': manifest}
    record(db, 'agent_context_served', run_id=run.id, negotiation_id=negotiation.id,
           context_hash=fingerprint({k: v for k, v in out.items() if k != 'manifest'}),
           rag_chunks=[chunk['chunk_id'] for chunk in manifest.get('rag', {}).get('chunks', [])],
           image_ids=[entry['image_id'] for entry in image_descriptions])
    db.commit()  # keeps the rag_retrieved and context audit events
    return out


@router.post('/audit')
def audit(body: AuditIn, request: Request, db=Depends(db_session),
          authorization: str | None = Header(default=None), x_service_key: str | None = Header(default=None),
          x_harness_key: str | None = Header(default=None)):
    """Harness-side tool events (requested / blocked / duplicate). Supplements the backend's own tool log."""
    lock_market(db)
    run, negotiation = harness(request, authorization, x_service_key, x_harness_key, db, body.scope)
    event = body.event
    manifest = event.manifest or {}
    record(db, 'harness_tool_event', run_id=run.id, negotiation_id=negotiation.id, call_id=event.call_id,
           tool=event.tool if event.tool in TOOL_NAMES else 'unknown', status=event.status, reason=event.reason,
           model=event.model, elapsed_ms=event.elapsed_ms,
           alert=event.status == 'execution_unknown' or event.reason in {
               'tool_call_budget_exhausted', 'side_effect_budget_exhausted', 'run_timeout',
               'dispatch_timeout', 'strategy_timeout',
           },
           manifest_hash=fingerprint(manifest),
           rag_chunks=[c.get('chunk_id') for c in manifest.get('rag', {}).get('chunks', []) if isinstance(c, dict)][:10])
    db.commit()
    return {}  # harness BackendHTTP always JSON-decodes the body


@router.post('/escalate-only')
def escalate_only(body: ScopeOnly, request: Request, response: Response, db=Depends(db_session),
                  authorization: str | None = Header(default=None), x_service_key: str | None = Header(default=None),
                  x_harness_key: str | None = Header(default=None)):
    """Three rejected tool calls in one turn: only escalation stays available (C-33)."""
    response.headers['Cache-Control'] = 'no-store'
    lock_market(db)
    run, negotiation = harness(request, authorization, x_service_key, x_harness_key, db, body.scope)
    if negotiation.state in OPEN_STATES and negotiation.state != 'escalated':
        from ..services.workflow import close_open_offers, publish_seller_review_notice
        publish_seller_review_notice(db,negotiation.id)
        negotiation.state = 'escalated'
        close_open_offers(db, negotiation.id, 'cancelled', include_confirmed=True)
        db.add(SecurityNotice(user_id=negotiation.seller_id,
                              message='The agent was limited to escalation after repeated rejected actions.'))
    # The 'escalated' state already narrows the tools to escalate_to_seller in
    # authorize() and in agent_tools.execute; run.allowed_tools stays as signed.
    record(db, 'agent_escalate_only', run_id=run.id, negotiation_id=negotiation.id)
    db.commit()
    return {}
