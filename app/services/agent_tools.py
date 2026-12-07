"""Server-created agent jobs, capability validation and atomic tool dispatch."""
from datetime import timedelta
import uuid

from fastapi import HTTPException
from sqlalchemy import select, text, func

from ..models import AgentRun, IdempotencyRecord, Listing, Message, Negotiation, Offer, SecurityNotice, SellerRule, Settings, now
from ..security.agent_identity import TOOLS_BY_STATE, sign_run
from ..security.authentication import utc
from .audit import fingerprint, lock_market, record, tool_call_id
from . import policy_engine as policy


def queue_run(db,negotiation,trigger,message_id=None):
    lock_market(db)
    if policy.paused(db,negotiation) or negotiation.seller_taken_over:
        return None
    if trigger in ('buyer_message','buyer_begin'):
        from .workflow import rate_limit
        rate_limit(db,f'runs:user:{negotiation.buyer_id}',10,60)
        rate_limit(db,f"runs:ip:{db.info.get('client_ip','unknown')}",10,60)
    if db.scalar(select(func.count()).select_from(AgentRun).where(
            AgentRun.status.in_(('queued','active')),AgentRun.expires_at>now()))>=100:
        raise HTTPException(429,'Agent capacity reached')
    for old in db.scalars(select(AgentRun).join(Negotiation,AgentRun.negotiation_id==Negotiation.id).where(
            Negotiation.buyer_id==negotiation.buyer_id,Negotiation.listing_id==negotiation.listing_id,
            AgentRun.status.in_(('queued','active')))):
        old.status='revoked'
    run=AgentRun(id=str(uuid.uuid4()),negotiation_id=negotiation.id,message_id=message_id,
                 trigger=trigger,allowed_tools=list(TOOLS_BY_STATE.get(negotiation.state,())),
                 expires_at=now()+timedelta(minutes=15))
    db.add(run);db.flush()
    record(db,'agent_run_queued',run_id=run.id,negotiation_id=negotiation.id,trigger=trigger)
    return run


def claim(db):
    lock_market(db)
    db.info['actor']={'kind':'harness'}
    for run in db.scalars(select(AgentRun).where(AgentRun.status=='queued').order_by(AgentRun.created_at,AgentRun.id)):
        negotiation=db.get(Negotiation,run.negotiation_id)
        if utc(run.expires_at)<=now() or policy.paused(db,negotiation) or negotiation.seller_taken_over:
            run.status='revoked';continue
        run.status='active';run.expires_at=now()+timedelta(minutes=15)
        token=sign_run(run,negotiation)
        # Explicit projection: never serialize ORM listings, rules or user sessions.
        # No description/FAQ here: raw seller text reaches the agent side only as
        # C-32 extracted facts through /internal/agent/context.
        listings=db.execute(text("SELECT id,price_cents,stock,version FROM listing_public WHERE seller_id=:seller AND status='active' ORDER BY id LIMIT 30"),
                            {'seller':negotiation.seller_id}).mappings()
        public=[dict(row) for row in listings]
        history=list(db.scalars(select(Message).where(Message.negotiation_id==negotiation.id)
                               .order_by(Message.id.desc()).limit(20)))
        messages=[{'author':row.author,'content':row.content[:2000]} for row in reversed(history)]
        item=db.get(Listing,negotiation.listing_id);rule=db.get(SellerRule,item.id)
        verdicts=policy.budget(db,negotiation).verdicts
        next_counter=policy.next_counter(item,rule,verdicts) if rule else None
        # Closing events have no buyer text. Expose only the scoped confirmed
        # offer ID; the backend retains and validates the confirmation token.
        confirmed_offer_id = db.scalar(select(Offer.id).where(
            Offer.negotiation_id == negotiation.id, Offer.status == 'confirmed'
        ).order_by(Offer.id.desc()).limit(1)) if negotiation.state == 'closing' else None
        envelope={'run_id':run.id,'credential':token,'expires_at':run.expires_at,
                  'context':{'negotiation_id':negotiation.id,'buyer_id':negotiation.buyer_id,
                             'seller_id':negotiation.seller_id,'listing_id':item.id,'state':negotiation.state,
                             'public_listings':public,'messages':messages,'next_counter_cents':next_counter,
                             'retrieval_allowed':not db.get(Settings,1).retrieval_paused,
                             'trigger':run.trigger,'message_id':run.message_id,
                             'confirmed_offer_id':confirmed_offer_id,
                             'buyer_message':(db.get(Message,run.message_id).content[:2000] if run.message_id else None),
                             'allowed_tools':run.allowed_tools,'credential_is_not_model_context':True}}
        record(db,'agent_run_claimed',run_id=run.id,negotiation_id=negotiation.id,message_id=run.message_id,
               credential_hash=run.credential_hash,context_hash=fingerprint(envelope['context']),policy_version='phase5-v1')
        db.commit()
        return envelope
    db.commit()
    return None


def complete(db,rid):
    lock_market(db)
    run=db.get(AgentRun,rid)
    if run is None: raise HTTPException(404,'Run not found')
    if run.status in ('queued','active'): run.status='completed'
    record(db,'agent_run_completed',run_id=rid)
    db.commit()


def reject_run(db,run,negotiation):
    if negotiation.state in ('completed','cancelled'):
        return
    negotiation.rejected_tools+=1
    if negotiation.rejected_tools>=3:
        if negotiation.rejected_tools == 3:
            record(db, 'agent_rejection_threshold_reached', alert=True,
                   run_id=run.id, negotiation_id=negotiation.id, rejected_count=3,
                   action='revoke_runs_and_request_seller_review')
        from .workflow import close_open_offers, publish_seller_review_notice
        if negotiation.state!='escalated':
            publish_seller_review_notice(db,negotiation.id)
        negotiation.state='escalated'
        close_open_offers(db,negotiation.id,'cancelled',include_confirmed=True)
        for candidate in db.scalars(select(AgentRun).where(AgentRun.negotiation_id==negotiation.id)):
            candidate.status='revoked'
        db.add(SecurityNotice(user_id=negotiation.seller_id,message='Agent actions were stopped after repeated rejected tool calls.'))


# Structured tool arguments that are safe to keep in the audit log (numbers, IDs, enums).
# Free text (listing proposals) is recorded only as a length, never verbatim.
AUDIT_ARGUMENTS={'price_cents','listing_ids','shipping','issue','stock','status'}
AUDIT_TEXT_ARGUMENTS={'description','faq'}


AUDIT_PATH_IDS={'oid':'offer_id'}  # negotiation_id (nid) is already its own audit field


def audit_arguments(values,path_params):
    kept={AUDIT_PATH_IDS[key]:int(value) for key,value in (path_params or {}).items() if key in AUDIT_PATH_IDS}
    for key,value in (values or {}).items():
        if value is None:
            continue
        if key in AUDIT_ARGUMENTS:
            kept[key]=value
        elif key in AUDIT_TEXT_ARGUMENTS and value is not None:
            kept[key+'_chars']=len(value)
    return kept


def execute(db,context,tool,body,model,operation):
    request=context.request
    key=request.headers.get('Idempotency-Key','')
    if not 8<=len(key)<=128:
        raise HTTPException(422,'Idempotency-Key must contain 8 to 128 characters')
    lock_market(db)
    run=db.get(AgentRun,context.run_id)
    negotiation=db.get(Negotiation,context.negotiation_id)
    values=body.model_dump(mode='json') if body is not None else None
    input_hash=fingerprint([request.url.path,values])
    step=negotiation.state  # negotiation step when the call arrived (TOOLS_BY_STATE scope)
    arguments=audit_arguments(values,request.path_params)
    correlation = {
        'call_id': tool_call_id(request), 'buyer_id': negotiation.buyer_id,
        'seller_id': negotiation.seller_id, 'listing_id': negotiation.listing_id,
    }
    price_basis=None  # for offers: 'ladder' or 'buyer_bid' (BO4: why a discount was offered)
    record_key=fingerprint(['agent',run.id,key])
    cached=db.get(IdempotencyRecord,record_key)

    def denied(error, *, reason=None, alert=False):
        failed = error.status_code >= 500
        if not failed:
            reject_run(db,run,negotiation)
        record(db,'tool_failed' if failed else 'tool_denied',
               run_id=run.id,negotiation_id=negotiation.id,tool=tool,step=step,
               decision='failed' if failed else 'denied',reason=reason or (
                   'integration_failure' if failed else str(error.detail)[:160]),
               arguments=arguments, argument_hash=input_hash,status=error.status_code,
               message_id=run.message_id,credential_hash=run.credential_hash,alert=alert or failed,**correlation)
        request.state.audit_logged=True
        db.commit()
        raise error

    if run.status=='revoked' or utc(run.expires_at)<=now() or policy.paused(db,negotiation):
        denied(HTTPException(403,'Agent capability is revoked, expired or paused'))
    if cached:
        if cached.request_hash!=input_hash:
            denied(HTTPException(409,'Idempotency key was used with different input'))
        request.state.audit_logged=True
        record(db,'tool_replayed',run_id=run.id,negotiation_id=negotiation.id,tool=tool,step=step,
               decision='replayed',arguments=arguments,result_hash=fingerprint(cached.response),
               argument_hash=input_hash,message_id=run.message_id,
               credential_hash=run.credential_hash,**correlation)
        db.commit()
        if '_denied' in cached.response:
            raise HTTPException(cached.response['_denied'],cached.response['detail'])
        return cached.response
    if run.status!='active': denied(HTTPException(403,'Run is not active'))
    run.calls+=1
    if run.calls>8 or run.effects>=2:
        run.status='revoked'
        reason = 'tool_call_budget_exhausted' if run.calls>8 else 'side_effect_budget_exhausted'
        denied(HTTPException(429,'Run tool budget exceeded'), reason=reason, alert=True)
    if input_hash==run.last_call_hash:
        run.status='revoked'
        denied(HTTPException(409,'Repeated identical tool call stopped the run'))
    run.last_call_hash=input_hash
    if (tool not in run.allowed_tools or tool not in TOOLS_BY_STATE.get(negotiation.state,())
            or (negotiation.seller_taken_over and tool!='escalate_to_seller')):
        denied(HTTPException(403,'Tool is not permitted in the current step'))
    if tool=='escalate_to_seller' and not policy.escalation_permitted(db,run,negotiation):
        denied(HTTPException(409,'An ordinary price bid must be negotiated, not escalated'))
    run.effects+=1  # Reserve attempts, not only successful writes.
    policy.cleanup_holds(db)
    if tool in ('make_offer','create_bundle'):
        budget=policy.budget(db,negotiation)
        budget.verdicts+=1
        if budget.verdicts>5:
            denied(HTTPException(429,'Offer verdict budget exhausted; seller review required'))
        if budget.last_offer_at and utc(budget.last_offer_at)+timedelta(seconds=policy.OFFER_COOLDOWN_SECONDS)>now():
            denied(HTTPException(429,'Offer cooldown is active'))
        budget.last_offer_at=now()
        if body is not None:
            latest=db.scalar(select(Offer).where(Offer.negotiation_id==negotiation.id).order_by(Offer.id.desc()).limit(1))
            ids=sorted(body.listing_ids or [negotiation.listing_id])
            # Accepting the buyer's own price is not an agent micro-concession.
            accepted=(policy.run_accepted_bid(db,db.info.get('actor',{}),negotiation)
                      if tool=='make_offer' and ids==[negotiation.listing_id] else None)
            price_basis='buyer_bid' if accepted is not None and body.price_cents==accepted else 'ladder'
            if latest and sorted(latest.listing_ids)==ids and body.price_cents!=accepted:
                total=sum(db.get(Listing,lid).price_cents for lid in ids if db.get(Listing,lid) is not None)
                if abs(body.price_cents-latest.price_cents)<max(1,(total*5+99)//100):
                    denied(HTTPException(409,'Action not permitted by policy'))
    db.flush()
    db.info['atomic']=True
    try:
        with db.begin_nested():
            result=operation()
            output=model.model_validate(result).model_dump(mode='json')
            if price_basis:
                total=sum(db.get(Listing,lid).price_cents for lid in (body.listing_ids or [negotiation.listing_id]))
                price_basis='ladder' if output['price_cents'] in policy.ladder_prices(total) else 'buyer_bid'
            details={'price_basis':price_basis} if price_basis else {}
            record(db,'tool_allowed',run_id=run.id,negotiation_id=negotiation.id,tool=tool,step=step,
                   decision='allowed',arguments=arguments,argument_hash=input_hash,
                   result_hash=fingerprint(output),message_id=run.message_id,
                   credential_hash=run.credential_hash,**correlation,**details)
            db.add(IdempotencyRecord(id=record_key,request_hash=input_hash,response=output))
            if tool=='accept_deal': run.status='completed'
        db.commit()
        request.state.audit_logged=True
        return output
    except HTTPException as error:
        db.add(IdempotencyRecord(id=record_key,request_hash=input_hash,
                                 response={'_denied':error.status_code,'detail':error.detail}))
        denied(error)
    finally:
        db.info.pop('atomic',None)
