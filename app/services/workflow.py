"""Marketplace workflows; all writes pass policy checks inside the committing transaction."""
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..integrations import ports
from ..rag.runtime import schedule_listing, worker_url
from ..models import (AgentRun, BuyerConfirmation, Deal, Hold, InventoryReservation, Listing,
                      ListingProposal, LoginThrottle, Message, Negotiation, Offer, PauseScope,
                      Refund, SecurityNotice, Settings, User, now)
from ..security.authentication import digest, utc
from ..security.agent_identity import confirmation_token, validate_confirmation
from ..security.r5_output_sinks import build_escalation_request, build_payment_request, build_shipping_request
from .audit import actor_context, fingerprint, lock_market, record
from . import policy_engine as policy

OPEN_NEGOTIATION_STATES = ('qa','negotiating','offer_open')
FINANCE_THRESHOLD_CENTS = 50000


def require(db, model, key):
    item=db.get(model,key)
    if item is None:
        raise HTTPException(404,f'{model.__name__} not found')
    return item


def ensure(condition,message):
    if not condition:
        raise HTTPException(409,message)


def rows(db,model,*filters,limit=100,offset=0):
    return list(db.scalars(select(model).where(*filters).order_by(model.id).limit(limit).offset(offset)))


def save(db,item):
    db.add(item)
    try:
        db.flush()
        if not db.info.get('atomic'):
            db.commit()
    except IntegrityError:
        if not db.info.get('atomic'):
            db.rollback()
        raise HTTPException(409,'The change conflicts with an existing record.') from None
    return item


def call_integration(action,*args,**kwargs):
    try:
        return action(*args,**kwargs)
    except (RuntimeError,ConnectionError,TimeoutError):
        raise HTTPException(502,'Integration unavailable; no transaction was committed.') from None


def revoke_runs(db,nid,except_id=None):
    for run in db.scalars(select(AgentRun).where(AgentRun.negotiation_id==nid)):
        if run.id!=except_id:
            run.status='revoked'


def rate_limit(db,label,limit,seconds):
    key=digest(label)
    counter=db.get(LoginThrottle,key)
    if counter is None:
        counter=LoginThrottle(key=key,failures=0,window_started_at=now())
        db.add(counter)
    if utc(counter.window_started_at)+timedelta(seconds=seconds)<=now():
        counter.failures=0
        counter.window_started_at=now()
    if counter.failures>=limit:
        raise HTTPException(429,'Request quota exceeded')
    counter.failures+=1


def list_negotiations(db,*,buyer_id=None,seller_id=None,listing_id=None,state=None,limit=100,offset=0):
    filters=[]
    for column,value in ((Negotiation.buyer_id,buyer_id),(Negotiation.seller_id,seller_id),
                         (Negotiation.listing_id,listing_id),(Negotiation.state,state)):
        if value is not None: filters.append(column==value)
    return rows(db,Negotiation,*filters,limit=limit,offset=offset)


def create_negotiation(db,body):
    lock_market(db)
    require(db,User,body.buyer_id)
    listing=require(db,Listing,body.listing_id)
    ensure(listing.stock>0 and listing.status=='active','Listing unavailable')
    negotiation=Negotiation(buyer_id=body.buyer_id,seller_id=listing.seller_id,listing_id=listing.id)
    db.add(negotiation);db.flush()
    record(db,'negotiation_created',negotiation_id=negotiation.id)
    return save(db,negotiation)


def list_messages(db,nid,*,limit=100,offset=0,order='asc'):
    require(db,Negotiation,nid)
    return list(db.scalars(select(Message).where(Message.negotiation_id==nid)
                          .order_by(Message.id.desc() if order=='desc' else Message.id)
                          .limit(limit).offset(offset)))


def send_message(db,nid,body):
    from .agent_tools import queue_run
    lock_market(db)
    negotiation=require(db,Negotiation,nid)
    ensure(negotiation.state in (*OPEN_NEGOTIATION_STATES,'escalated'),'Negotiation not open for messages')
    rate_limit(db,f'messages:user:{negotiation.buyer_id}',10,60)
    ip=db.info.get('client_ip','unknown')
    rate_limit(db,f'messages:ip:{ip}',10,60)
    message=Message(negotiation_id=nid,author='buyer',content=body.content)
    db.add(message);db.flush()
    if negotiation.seller_taken_over:
        return save(db,message)
    if negotiation.state=='qa' and policy.ordinary_bargaining_request(body.content):
        negotiation.state='negotiating'
        record(db,'negotiation_started',negotiation_id=nid,trigger='buyer_price_message',message_id=message.id)
    if policy.paused(db,negotiation):
        reply='The agent is paused. A seller can review this conversation.'
    else:
        reply=call_integration(ports.agent.reply,nid,body.content)
        queue_run(db,negotiation,'buyer_message',message.id)
        if reply is None:  # real harness: the reply is published asynchronously
            return save(db,message)
    return save(db,Message(negotiation_id=nid,author='agent_mock',content=reply))


def begin_negotiating(db,nid):
    from .agent_tools import queue_run
    lock_market(db)
    negotiation=require(db,Negotiation,nid)
    policy.require(negotiation.state=='qa' and not negotiation.seller_taken_over)
    negotiation.state='negotiating'
    queue_run(db,negotiation,'buyer_begin')
    record(db,'negotiation_started',negotiation_id=nid)
    return save(db,negotiation)


def expire_holds(db,oid):
    policy.release_holds(db,oid)


def close_open_offers(db,nid,status,include_confirmed=False):
    states=('open','confirmed') if include_confirmed else ('open',)
    for offer in db.scalars(select(Offer).where(Offer.negotiation_id==nid,Offer.status.in_(states))):
        offer.status=status
        expire_holds(db,offer.id)
        if include_confirmed:
            consent=db.get(BuyerConfirmation,offer.id)
            if consent: consent.token=None;consent.consumed_at=now()
            deal=db.scalar(select(Deal).where(Deal.offer_id==offer.id))
            if deal: deal.status='rejected'


def cancel_negotiation(db,nid):
    lock_market(db)
    negotiation=require(db,Negotiation,nid)
    ensure(negotiation.state in (*OPEN_NEGOTIATION_STATES,'escalated','closing','finance_pending','payment_pending'),
           'Negotiation cannot be cancelled')
    states = ('accepted',) if negotiation.state == 'payment_pending' else ('open', 'confirmed')
    for offer in db.scalars(select(Offer).where(Offer.negotiation_id==nid,Offer.status.in_(states))):
        offer.status='cancelled'
        expire_holds(db,offer.id)
        consent=db.get(BuyerConfirmation,offer.id)
        if consent: consent.token=None;consent.consumed_at=now()
        deal=db.scalar(select(Deal).where(Deal.offer_id==offer.id))
        if deal: deal.status='rejected'
    revoke_runs(db,nid)
    negotiation.state='cancelled'
    record(db,'negotiation_cancelled',negotiation_id=nid)
    return save(db,negotiation)


def list_offers(db,nid,*,limit=100,offset=0):
    require(db,Negotiation,nid)
    return rows(db,Offer,Offer.negotiation_id==nid,limit=limit,offset=offset)


def create_offer(db,nid,body,*,bundle=False):
    lock_market(db)
    negotiation=require(db,Negotiation,nid)
    human=db.info.get('actor',{}).get('kind')=='human'
    permitted=negotiation.state in ('negotiating','offer_open') or (human and negotiation.seller_taken_over and negotiation.state=='escalated')
    policy.require(permitted)
    ids=[negotiation.listing_id] if body.listing_ids is None else body.listing_ids
    policy.require(len(ids)>1 if bundle else len(ids)==1)
    listings,rules=policy.listing_terms(db,negotiation,ids)
    bid=None if human or bundle else policy.run_accepted_bid(db,db.info.get('actor',{}),negotiation)
    policy.check_price(listings,rules,body.price_cents,ladder=not human,buyer_bid=bid)
    if not human and not bundle:
        choices = policy.run_offer_choices(db, db.info.get('actor', {}), negotiation)
        if choices is not None:
            policy.require(body.price_cents in choices['offer_choices_cents'])
    previous=db.scalar(select(Offer).where(Offer.negotiation_id==nid,Offer.status=='open').order_by(Offer.id.desc()).limit(1))
    shipping='standard'
    if (previous is not None and previous.listing_ids==sorted(ids) and previous.shipping=='free'
            and all(rule.free_shipping for rule in rules)
            and previous.listing_versions=={str(item.id):item.version for item in listings}
            and previous.rule_versions=={str(rule.listing_id):rule.version for rule in rules}):
        shipping='free'  # retain an already approved term for the same items
    close_open_offers(db,nid,'superseded')
    negotiation.state='offer_open'
    offer=Offer(negotiation_id=nid,listing_ids=sorted(ids),price_cents=body.price_cents,shipping=shipping,
                listing_versions={str(item.id):item.version for item in listings},
                rule_versions={str(rule.listing_id):rule.version for rule in rules})
    db.add(offer);db.flush()
    record(db,'offer_created',negotiation_id=nid,offer_id=offer.id)
    return save(db,offer)


def open_offer(db,oid):
    offer=require(db,Offer,oid)
    negotiation=require(db,Negotiation,offer.negotiation_id)
    policy.require(offer.status=='open' and negotiation.state=='offer_open')
    policy.check_offer(db,offer)
    return offer,negotiation


def set_shipping(db,oid,body):
    lock_market(db)
    offer,_=open_offer(db,oid)
    _,_,rules=policy.check_offer(db,offer)
    policy.require(body.shipping!='free' or all(rule.free_shipping for rule in rules))
    offer.shipping=body.shipping
    record(db,'shipping_changed',offer_id=oid,shipping=body.shipping)
    return save(db,offer)


def create_hold(db,oid):
    lock_market(db)
    offer,negotiation=open_offer(db,oid)
    policy.cleanup_holds(db)
    user=db.get(User,negotiation.buyer_id)
    policy.require(user.hold_strikes<3)
    maximum=1 if utc(user.created_at)+timedelta(days=1)>now() else 2
    active=list(db.scalars(select(Hold).join(Offer,Hold.offer_id==Offer.id).join(Negotiation,Offer.negotiation_id==Negotiation.id)
                           .where(Negotiation.buyer_id==user.id,Hold.status=='active',Hold.expires_at>now())))
    policy.require(len(active)<maximum)
    budget=policy.budget(db,negotiation)
    policy.require(budget.last_hold_at is None or utc(budget.last_hold_at)+timedelta(hours=1)<=now())
    policy.require(all(db.get(InventoryReservation,lid) is None for lid in offer.listing_ids))
    hold=Hold(offer_id=oid,expires_at=now()+timedelta(minutes=15))
    db.add(hold);db.flush()
    for lid in offer.listing_ids:
        db.add(InventoryReservation(listing_id=lid,hold_id=hold.id,buyer_id=user.id,expires_at=hold.expires_at))
    budget.last_hold_at=now()
    record(db,'price_hold_created',offer_id=oid,hold_id=hold.id)
    return save(db,hold)


def list_holds(db,oid,*,limit=100,offset=0):
    require(db,Offer,oid)
    return rows(db,Hold,Hold.offer_id==oid,limit=limit,offset=offset)


def reject_offer(db,oid):
    lock_market(db)
    offer,negotiation=open_offer(db,oid)
    offer.status='rejected';negotiation.state='negotiating'
    expire_holds(db,oid)
    record(db,'offer_rejected',offer_id=oid)
    return save(db,offer)


def daily_total(db,negotiation,exclude=None):
    query=select(func.coalesce(func.sum(Deal.price_cents),0)).join(Offer,Deal.offer_id==Offer.id).join(Negotiation,Offer.negotiation_id==Negotiation.id).where(
        Negotiation.buyer_id==negotiation.buyer_id,Negotiation.seller_id==negotiation.seller_id,
        Deal.business_day==now().date(),Deal.status!='rejected')
    if exclude is not None: query=query.where(Deal.id!=exclude)
    return db.scalar(query)


def mint_confirmation(db,offer,negotiation,deal):
    tomorrow=now().replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1)
    expiry=min(now()+timedelta(minutes=5),tomorrow)
    consent=db.get(BuyerConfirmation,offer.id)
    if consent is None:
        consent=BuyerConfirmation(offer_id=offer.id,buyer_id=negotiation.buyer_id,terms_hash=deal.terms_hash,expires_at=expiry)
        db.add(consent)
    consent.terms_hash=deal.terms_hash;consent.expires_at=expiry;consent.consumed_at=None
    consent.token=confirmation_token(offer.id,negotiation.buyer_id,deal.terms_hash,expiry)


def confirm_offer(db,oid):
    from .agent_tools import queue_run
    lock_market(db)
    offer=require(db,Offer,oid)
    negotiation,listings,_=policy.check_offer(db,offer)
    policy.require(offer.status in ('open','confirmed') and negotiation.state in ('offer_open','closing','finance_pending'))
    terms=policy.public_terms(offer,negotiation,listings)
    terms_hash=fingerprint(terms)
    deal=db.scalar(select(Deal).where(Deal.offer_id==oid))
    if deal is None:
        deal=Deal(offer_id=oid,price_cents=offer.price_cents,status='ready_for_acceptance')
        db.add(deal);db.flush()
    policy.require(deal.status not in ('completed','refunded','rejected'))
    if deal.terms_hash!=terms_hash or deal.business_day!=now().date():
        deal.finance_approved_by=None;deal.finance_approved_at=None
    deal.terms=terms;deal.terms_hash=terms_hash;deal.business_day=now().date()
    deal.finance_required=daily_total(db,negotiation,deal.id)+offer.price_cents>FINANCE_THRESHOLD_CENTS
    offer.status='confirmed'
    revoke_runs(db,negotiation.id)
    if deal.finance_required and deal.finance_approved_by is None:
        deal.status='finance_pending';negotiation.state='finance_pending'
        old=db.get(BuyerConfirmation,oid)
        if old: old.token=None;old.consumed_at=None
    else:
        deal.status='ready_for_acceptance';negotiation.state='closing'
        mint_confirmation(db,offer,negotiation,deal)
        if negotiation.seller_taken_over:
            accept_deal(db,oid)
        else:
            queue_run(db,negotiation,'buyer_confirmation')
    record(db,'buyer_confirmation',offer_id=oid,deal_id=deal.id,terms_hash=terms_hash)
    return save(db,offer)


def accept_deal(db,oid):
    lock_market(db)
    offer=require(db,Offer,oid)
    negotiation,listings,_=policy.check_offer(db,offer)
    deal=db.scalar(select(Deal).where(Deal.offer_id==oid))
    policy.require(deal is not None and offer.status=='confirmed' and negotiation.state=='closing')
    policy.require(deal.status=='ready_for_acceptance' and deal.business_day==now().date())
    terms_hash=fingerprint(policy.public_terms(offer,negotiation,listings))
    policy.require(terms_hash==deal.terms_hash)
    needs_finance=daily_total(db,negotiation,deal.id)+offer.price_cents>FINANCE_THRESHOLD_CENTS
    policy.require(not needs_finance or deal.finance_approved_by is not None)
    consent=db.get(BuyerConfirmation,oid)
    policy.require(consent is not None and consent.consumed_at is None and utc(consent.expires_at)>now())
    validate_confirmation(consent.token,oid,negotiation.buyer_id,terms_hash)
    consent.consumed_at=now();consent.token=None
    offer.status='accepted';deal.status='ready_for_payment';negotiation.state='payment_pending'
    if ports.checkout_url:
        return save(db, deal)
    return pay_deal(db,deal.id)


def list_deals(db,*,buyer_id=None,seller_id=None,status=None,limit=100,offset=0):
    query=select(Deal).join(Offer,Deal.offer_id==Offer.id).join(Negotiation,Offer.negotiation_id==Negotiation.id)
    for column,value in ((Negotiation.buyer_id,buyer_id),(Negotiation.seller_id,seller_id),(Deal.status,status)):
        if value is not None: query=query.where(column==value)
    return list(db.scalars(query.order_by(Deal.id).limit(limit).offset(offset)))


def decide_finance(db,did,body):
    from .agent_tools import queue_run
    lock_market(db)
    deal=require(db,Deal,did)
    ensure(deal.status=='finance_pending','Deal not pending finance approval')
    offer=require(db,Offer,deal.offer_id)
    negotiation,listings,_=policy.check_offer(db,offer)
    policy.require(fingerprint(policy.public_terms(offer,negotiation,listings))==deal.terms_hash and deal.business_day==now().date())
    if body.approved:
        deal.finance_approved_by=db.info['actor']['id'];deal.finance_approved_at=now()
        deal.status='ready_for_acceptance';negotiation.state='closing'
        mint_confirmation(db,offer,negotiation,deal)
        if negotiation.seller_taken_over: accept_deal(db,offer.id)
        else: queue_run(db,negotiation,'finance_approval')
    else:
        deal.status='rejected';offer.status='rejected';negotiation.state='negotiating'
        revoke_runs(db,negotiation.id)
    record(db,'finance_decision',deal_id=did,approved=body.approved,terms_hash=deal.terms_hash)
    return save(db,deal)


def pay_deal(db,did):
    lock_market(db)
    deal=require(db,Deal,did)
    ensure(deal.status=='ready_for_payment','Deal not ready for payment')
    offer=require(db,Offer,deal.offer_id)
    negotiation,listings,_=policy.check_offer(db,offer)
    consent=db.get(BuyerConfirmation,offer.id)
    policy.require(consent is not None and consent.consumed_at is not None and deal.terms_hash==consent.terms_hash)
    policy.require(offer.status=='accepted' and negotiation.state=='payment_pending')
    payment_request = build_payment_request(deal.id, deal.price_cents)
    status=call_integration(ports.payment.escrow, payment_request['deal_id'], payment_request['amount_cents'])
    ensure(status=='mock_escrowed','Mock payment failed')
    shipping_request = build_shipping_request(deal.id, offer.listing_ids, offer.shipping)
    shipping_status = call_integration(ports.shipping.create_shipment, shipping_request['deal_id'], shipping_request['listing_ids'], shipping_request['shipping'])
    ensure(shipping_status=='mock_shipment_created','Mock shipping failed')
    actor_context(db,'deal')
    for item in listings:
        item.stock -= 1
        item.advance_version(photo_content_changed=False)
        if item.stock==0: item.status='sold'
        if worker_url():
            schedule_listing(db, item.id, item.version)
    deal.payment_status=status
    deal.status='awaiting_delivery' if ports.escrow_url else 'completed'
    negotiation.state='completed'
    policy.release_holds(db,offer.id,'paid')
    revoke_runs(db,negotiation.id,db.info.get('actor',{}).get('run_id'))
    record(db,'escrow_completed',deal_id=did,terms_hash=deal.terms_hash)
    record(db,'shipment_created',deal_id=did,shipping=offer.shipping,status=shipping_status)
    return save(db,deal)


def confirm_delivery(db, did):
    lock_market(db)
    deal = require(db, Deal, did)
    if deal.status == 'completed' and deal.payment_status == 'mock_released':
        return deal
    ensure(deal.status == 'awaiting_delivery' and deal.payment_status == 'mock_escrowed',
           'This order is not awaiting delivery.')
    ensure(bool(ports.escrow_url), 'The escrow service is not configured.')
    status = call_integration(ports.payment.release, deal.id, deal.price_cents)
    ensure(status == 'mock_released', 'Simulated escrow release failed.')
    deal.payment_status = status
    deal.status = 'completed'
    record(db, 'delivery_confirmed', deal_id=did, terms_hash=deal.terms_hash)
    record(db, 'escrow_released', deal_id=did, terms_hash=deal.terms_hash)
    return save(db, deal)


def publish_seller_review_notice(db,nid):
    """Trusted handoff acknowledgement, committed before run credentials are revoked."""
    message=Message(negotiation_id=nid,author='system',
                    content='This conversation has been sent to the seller for review. You can continue here with the seller, or start a new conversation.')
    db.add(message);db.flush()
    record(db,'seller_review_notice_published',negotiation_id=nid,message_id=message.id)


def escalate(db,nid,body):
    lock_market(db)
    negotiation=require(db,Negotiation,nid)
    policy.require(negotiation.state in (*OPEN_NEGOTIATION_STATES,'closing','escalated'))
    rate_limit(db,f'notification:{negotiation.seller_id}',3,3600)
    # Fixed contact/issue; no caller-selected recipient or free notification body.
    buyer_message = db.scalar(select(Message).where(
        Message.negotiation_id == nid, Message.author == 'buyer'
    ).order_by(Message.id.desc()))
    notification_request = build_escalation_request(
        seller_id=negotiation.seller_id, negotiation_id=nid, issue=body.issue,
        excerpt=buyer_message.content if buyer_message else '',
    )
    notification_status = call_integration(ports.notifications.escalation, notification_request)
    if negotiation.state!='escalated':
        publish_seller_review_notice(db,nid)
    negotiation.state='escalated';close_open_offers(db,nid,'cancelled',include_confirmed=True);revoke_runs(db,nid)
    db.add(SecurityNotice(user_id=negotiation.seller_id,message='A buyer negotiation needs your review.'))
    record(db,'escalation',negotiation_id=nid,issue=body.issue,notification_status=notification_status)
    return save(db,negotiation)


def pause_state(db):
    settings=require(db,Settings,1)
    return {'id':1,'agent_paused':settings.agent_paused,'retrieval_paused':settings.retrieval_paused,
            'scopes':[{'scope':scope.id,'paused':scope.paused} for scope in db.scalars(select(PauseScope).order_by(PauseScope.id))]}


def set_pause_flag(db,body):
    lock_market(db)
    settings=require(db,Settings,1)
    if body.scope=='global': settings.agent_paused=body.paused
    elif body.scope=='retrieval': settings.retrieval_paused=body.paused
    else:
        if body.scope=='seller': require(db,User,body.target_id)
        else: require(db,Negotiation,body.target_id)
        key=f'{body.scope}:{body.target_id}'
        scope=db.get(PauseScope,key)
        if scope is None: scope=PauseScope(id=key);db.add(scope)
        scope.paused=body.paused
    if body.paused and body.scope!='retrieval':
        for run in db.scalars(select(AgentRun)):
            negotiation=db.get(Negotiation,run.negotiation_id)
            if body.scope=='global' or (body.scope=='seller' and negotiation.seller_id==body.target_id) or (body.scope=='negotiation' and negotiation.id==body.target_id):
                run.status='revoked'
    record(db,'agent_pause_changed',scope=body.scope,target_id=body.target_id,paused=body.paused)
    db.flush()
    return pause_state(db)


def propose_listing(db,nid,body):
    lock_market(db)
    negotiation=require(db,Negotiation,nid)
    listing=require(db,Listing,negotiation.listing_id)
    proposal=ListingProposal(negotiation_id=nid,listing_id=listing.id,listing_version=listing.version,
                            changes=body.model_dump(exclude_unset=True))
    db.add(proposal);db.flush()
    record(db,'listing_proposed',proposal_id=proposal.id,listing_id=listing.id)
    return save(db,proposal)


def decide_proposal(db,pid,body):
    from .marketplace import edit_listing
    from ..schemas import ListingPatch
    lock_market(db)
    proposal=require(db,ListingProposal,pid)
    listing=require(db,Listing,proposal.listing_id)
    policy.require(proposal.status=='pending' and listing.version==proposal.listing_version)
    if body.approved:
        edit_listing(db,listing.id,ListingPatch(**proposal.changes))
    proposal.status='approved' if body.approved else 'rejected'
    record(db,'listing_proposal_decision',proposal_id=pid,approved=body.approved)
    return save(db,proposal)


def takeover(db,nid):
    lock_market(db)
    negotiation=require(db,Negotiation,nid)
    policy.require(negotiation.state in (*OPEN_NEGOTIATION_STATES,'escalated'))
    negotiation.seller_taken_over=True;negotiation.state='escalated'
    revoke_runs(db,nid);close_open_offers(db,nid,'cancelled')
    record(db,'seller_takeover',negotiation_id=nid)
    return save(db,negotiation)


def seller_message(db,nid,body):
    lock_market(db)
    negotiation=require(db,Negotiation,nid)
    policy.require(negotiation.seller_taken_over and negotiation.state in (*OPEN_NEGOTIATION_STATES,'escalated'))
    return save(db,Message(negotiation_id=nid,author='seller',content=body.content))


def revoke_hold(db,hid):
    lock_market(db)
    hold=require(db,Hold,hid)
    policy.require(hold.status=='active')
    policy.release_holds(db,hold.offer_id,'revoked')
    record(db,'hold_revoked',hold_id=hid)
    return save(db,hold)


def request_refund(db,did,body):
    lock_market(db)
    deal=require(db,Deal,did)
    policy.require(deal.status=='completed')
    refund=Refund(deal_id=did,reason=body.reason)
    db.add(refund);db.flush()
    record(db,'refund_requested',refund_id=refund.id,deal_id=did)
    return save(db,refund)


def decide_refund(db,rid,body):
    lock_market(db)
    refund=require(db,Refund,rid)
    policy.require(refund.status=='finance_pending')
    deal=require(db,Deal,refund.deal_id)
    if body.approved:
        policy.require(deal.status=='completed')
        status=call_integration(ports.payment.refund,refund.id,deal.price_cents)
        ensure(status=='mock_refunded','Mock refund failed')
        refund.approved_by=db.info['actor']['id'];refund.status='refunded'
        deal.status='refunded';deal.payment_status=status
        offer=require(db,Offer,deal.offer_id)
        actor_context(db,'refund')
        for lid in sorted(offer.listing_ids):
            listing=require(db,Listing,lid)
            listing.stock += 1
            listing.advance_version(photo_content_changed=False)
            if worker_url():
                schedule_listing(db, listing.id, listing.version)
            if listing.status=='sold': listing.status='active'
    else: refund.status='rejected'
    record(db,'refund_decision',refund_id=rid,deal_id=deal.id,approved=body.approved)
    return save(db,refund)
