"""Real HTTP service identities and adversarial transaction tests; no auth overrides."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import hashlib
import hmac
import json
import uuid

from fastapi.testclient import TestClient
import jwt
import pytest
from sqlalchemy import func, inspect, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app import main
from app.integrations import ports
from app.models import (AgentRun, BuyerBudget, BuyerConfirmation, Deal, Event, Hold,
                        InventoryReservation, Listing, Message, Negotiation, Offer, Settings, User, now)
from app.security import agent_identity as identity
from app.services import audit
from test_security import authenticated

P='/api/v1'


def human(c,engine,uid):
    authenticated(c,engine,uid)


def start(c,engine,buyer=1,listing=1):
    human(c,engine,buyer)
    response=c.post(P+'/negotiations',json={'listing_id':listing})
    assert response.status_code==201,response.text
    return response.json()['id']


def message(c,engine,nid,buyer=1):
    human(c,engine,buyer)
    if c.get(P+f'/negotiations/{nid}').json()['state']=='qa':
        assert c.post(P+f'/negotiations/{nid}/begin').status_code==200
    result=c.post(P+f'/negotiations/{nid}/messages',json={'content':'Please discuss the stored listing terms.'})
    assert result.status_code==200,result.text


def claim(c):
    c.cookies.clear()
    response=c.post(P+'/internal/agent-runs/claim',headers={'X-Harness-Key':identity.service_secrets()['harness_key']})
    assert response.status_code==200,response.text
    return response.json()


def tool(c,envelope,path,body=None,key=None):
    c.cookies.clear()
    headers={'X-MCP-Key':identity.service_secrets()['mcp_key'],
             'Authorization':'Bearer '+envelope['credential'],
             'Idempotency-Key':key or str(uuid.uuid4())}
    return c.post(P+path,headers=headers,**({'json':body} if body is not None else {}))


def quote(c,engine,nid,price=27000,buyer=1,ids=None):
    message(c,engine,nid,buyer)
    envelope=claim(c)
    name='create_bundle' if ids and len(ids)>1 else 'make_offer'
    body={'price_cents':price}
    if ids: body['listing_ids']=ids
    response=tool(c,envelope,f'/internal/negotiations/{nid}/tools/{name}',body)
    assert response.status_code==200,response.text
    return response.json()['id'],envelope


def confirm(c,engine,oid,buyer=1,key=None):
    human(c,engine,buyer)
    response=c.post(P+f'/offers/{oid}/confirm',headers={'Idempotency-Key':key or str(uuid.uuid4())})
    assert response.status_code==200,response.text
    deals=c.get(P+'/deals').json()
    return next(item for item in deals if item['offer_id']==oid)


def advance_cooldown(engine,nid):
    with Session(engine) as db:
        negotiation=db.get(Negotiation,nid)
        budget=db.get(BuyerBudget,(negotiation.buyer_id,negotiation.listing_id))
        if budget: budget.last_offer_at=now()-timedelta(seconds=10)
        db.commit()


def test_real_service_scope_manifest_and_private_data(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);message(c,database_engine,nid)
    human(c,database_engine,3)
    assert c.post(P+'/internal/agent-runs/claim',headers={'X-Harness-Key':identity.service_secrets()['harness_key']}).status_code==403
    envelope=claim(c)
    encoded=json.dumps(envelope['context'])
    assert all(field not in encoded for field in ('reserve_cents','max_discount_percent','password_hash','totp_secret'))
    assert envelope['credential'] not in encoded
    result=tool(c,envelope,f'/internal/negotiations/{nid}/tools/make_offer',{'price_cents':27000})
    assert result.status_code==200,result.text
    oid=result.json()['id']
    second=start(c,database_engine,buyer=5)
    assert tool(c,envelope,f'/internal/negotiations/{second}/tools/make_offer',{'price_cents':27000}).status_code==403
    c.cookies.clear()
    assert c.get(P+'/seller/listings/1/rules',headers={'X-MCP-Key':identity.service_secrets()['mcp_key'],'Authorization':'Bearer '+envelope['credential']}).status_code==401
    # FastAPI may retain included routers lazily; inspect its public path map.
    routes={path.rsplit('/',1)[-1] for path in main.app.openapi()['paths'] if '/tools/' in path}
    assert routes=={'make_offer','create_bundle','create_price_hold','set_shipping_terms','accept_deal','escalate_to_seller','update_listing'}
    assert oid>0


def test_forged_expired_and_wrong_audience_credentials_are_denied(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);message(c,database_engine,nid);envelope=claim(c)
    claims=jwt.decode(envelope['credential'],identity.service_secrets()['signing_key'],algorithms=['HS256'],audience='bazaar-tools')
    for patch in ({'exp':int(now().timestamp())-1},{'aud':'other-service'},{'negotiation_id':999}):
        bad=dict(envelope)
        bad['credential']=jwt.encode({**claims,**patch},identity.service_secrets()['signing_key'],algorithm='HS256')
        assert tool(c,bad,f'/internal/negotiations/{nid}/tools/make_offer',{'price_cents':27000}).status_code==403
    bad=dict(envelope);bad['credential']=envelope['credential'][:-12]+'invalidtoken'
    assert tool(c,bad,f'/internal/negotiations/{nid}/tools/make_offer',{'price_cents':27000}).status_code==403
    with Session(database_engine) as db:
        db.get(AgentRun,envelope['run_id']).expires_at=now()-timedelta(seconds=1);db.commit()
    assert tool(c,envelope,f'/internal/negotiations/{nid}/tools/make_offer',{'price_cents':27000}).status_code==403


def test_mcp_identity_and_negotiation_token_are_both_required(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);message(c,database_engine,nid);envelope=claim(c)
    c.cookies.clear()
    path=P+f'/internal/negotiations/{nid}/tools/make_offer'
    assert c.post(path,json={'price_cents':27000},headers={'Authorization':'Bearer '+envelope['credential']}).status_code==401
    assert c.post(path,json={'price_cents':27000},headers={'X-MCP-Key':identity.service_secrets()['mcp_key']}).status_code==401


def test_policy_rejections_are_generic_and_count_toward_verdict_budget(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine)
    details=[]
    for price in (25000,26000):
        message(c,database_engine,nid);envelope=claim(c)
        advance_cooldown(database_engine,nid)
        response=tool(c,envelope,f'/internal/negotiations/{nid}/tools/make_offer',{'price_cents':price})
        assert response.status_code==409
        details.append(response.json())
    assert details[0]==details[1]=={'detail':'Action not permitted by policy'}
    with Session(database_engine) as db:
        assert db.get(BuyerBudget,(1,1)).verdicts==2
        assert db.scalars(select(Offer)).all()==[]


def test_cross_seller_bundle_is_rejected(raw_client,database_engine):
    from app.models import SellerRule
    with Session(database_engine) as db:
        db.add(User(id=6,name='Other seller',role='seller'));db.flush()
        db.add(Listing(id=50,seller_id=6,title='Other',description='Synthetic',price_cents=30000));db.flush()
        db.add(SellerRule(listing_id=50,reserve_cents=20000,max_discount_percent=20));db.commit()
    c=raw_client;nid=start(c,database_engine);message(c,database_engine,nid);envelope=claim(c)
    assert tool(c,envelope,f'/internal/negotiations/{nid}/tools/create_bundle',{'listing_ids':[1,50],'price_cents':54000}).status_code==409


def test_offer_and_per_message_budgets(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine)
    for price in (30000,28500,27000,25500,30000):
        advance_cooldown(database_engine,nid)
        quote(c,database_engine,nid,price)
    advance_cooldown(database_engine,nid)
    message(c,database_engine,nid);envelope=claim(c)
    assert tool(c,envelope,f'/internal/negotiations/{nid}/tools/make_offer',{'price_cents':28500}).status_code==429
    with Session(database_engine) as db:
        assert len(db.scalars(select(Offer)).all())==5


def test_tool_retry_is_idempotent_and_key_cannot_change_input(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);message(c,database_engine,nid);envelope=claim(c)
    path=f'/internal/negotiations/{nid}/tools/make_offer';key=str(uuid.uuid4())
    first=tool(c,envelope,path,{'price_cents':27000},key)
    second=tool(c,envelope,path,{'price_cents':27000},key)
    assert first.status_code==second.status_code==200
    assert first.json()==second.json()
    assert tool(c,envelope,path,{'price_cents':28500},key).status_code==409
    with Session(database_engine) as db:
        assert db.get(AgentRun,envelope['run_id']).effects==1
        assert len(db.scalars(select(Offer)).all())==1
        assert audit.verify(db)['valid'] is True


def test_repeated_calls_and_wrong_step_stop_agent(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);oid,envelope=quote(c,database_engine,nid)
    path=f'/internal/negotiations/{nid}/tools/make_offer'
    assert tool(c,envelope,path,{'price_cents':27000}).status_code==409
    assert tool(c,envelope,f'/internal/offers/{oid}/tools/accept_deal').status_code==403


def test_shipping_and_quote_versions_are_checked(raw_client,database_engine,bundle_enabled):
    c=raw_client;nid=start(c,database_engine);oid,_=quote(c,database_engine,nid,58500,ids=[1,2])
    message(c,database_engine,nid);envelope=claim(c)
    assert tool(c,envelope,f'/internal/offers/{oid}/tools/set_shipping_terms',{'shipping':'free'}).status_code==409
    human(c,database_engine,2)
    assert c.put(P+'/seller/listings/1/rules',json={'reserve_cents':24100,'max_discount_percent':15,'free_shipping':True}).status_code==200
    human(c,database_engine,1)
    assert c.post(P+f'/offers/{oid}/confirm').status_code==409


def test_confirmation_is_backend_only_single_use_and_payment_idempotent(raw_client,database_engine,monkeypatch):
    c=raw_client;nid=start(c,database_engine);oid,_=quote(c,database_engine,nid)
    deal=confirm(c,database_engine,oid,key='confirm-once-key')
    envelope=claim(c)
    with Session(database_engine) as db:
        token=db.get(BuyerConfirmation,oid).token
    assert token not in json.dumps(envelope)
    calls=[]
    monkeypatch.setattr(ports.payment,'escrow',lambda *args: calls.append(args) or 'mock_escrowed')
    key='execute-once-key';path=f'/internal/offers/{oid}/tools/accept_deal'
    result=tool(c,envelope,path,key=key)
    assert result.status_code==200,result.text
    assert result.json()['status']=='completed'
    again=tool(c,envelope,path,key=key)
    assert again.status_code==200 and again.json()==result.json()
    assert len(calls)==1
    with Session(database_engine) as db:
        assert db.get(BuyerConfirmation,oid).consumed_at is not None
        assert db.get(BuyerConfirmation,oid).token is None
        assert db.get(Listing,1).stock==0
        assert db.get(Deal,deal['id']).status=='completed'

        entries = list(db.scalars(select(Event).order_by(Event.id)))
        confirmation = next(entry for entry in entries if entry.kind == 'buyer_confirmation')
        acceptance = next(entry for entry in entries if entry.kind == 'tool_allowed'
                          and entry.details.get('tool') == 'accept_deal')
        escrow = next(entry for entry in entries if entry.kind == 'escrow_completed')
        assert confirmation.id < acceptance.id and confirmation.id < escrow.id
        assert confirmation.details['actor']['id'] == 1
        assert confirmation.details['offer_id'] == acceptance.details['arguments']['offer_id'] == oid
        assert confirmation.details['deal_id'] == escrow.details['deal_id'] == deal['id']
        assert confirmation.details['terms_hash'] == escrow.details['terms_hash']
        assert acceptance.details['run_id'] == envelope['run_id']
        assert audit.verify(db)['valid'] is True


def test_expired_consent_cannot_charge_and_buyer_can_reconfirm(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);oid,_=quote(c,database_engine,nid)
    confirm(c,database_engine,oid);envelope=claim(c)
    with Session(database_engine) as db:
        db.get(BuyerConfirmation,oid).expires_at=now()-timedelta(seconds=1);db.commit()
    assert tool(c,envelope,f'/internal/offers/{oid}/tools/accept_deal').status_code==409
    with Session(database_engine) as db: assert db.get(Listing,1).stock==1
    confirm(c,database_engine,oid);fresh=claim(c)
    assert tool(c,fresh,f'/internal/offers/{oid}/tools/accept_deal').json()['status']=='completed'


def test_global_kill_switch_revokes_credentials_permanently(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);message(c,database_engine,nid);envelope=claim(c)
    human(c,database_engine,3)
    assert c.put(P+'/admin/kill-switch',json={'paused':True}).status_code==200
    path=f'/internal/negotiations/{nid}/tools/make_offer'
    assert tool(c,envelope,path,{'price_cents':27000}).status_code==403
    human(c,database_engine,3)
    assert c.put(P+'/admin/kill-switch',json={'paused':False}).status_code==200
    assert tool(c,envelope,path,{'price_cents':27000}).status_code==403


def test_listing_proposal_requires_fresh_seller_approval(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);message(c,database_engine,nid);envelope=claim(c)
    path=f'/internal/negotiations/{nid}/tools/update_listing'
    assert tool(c,envelope,path,{'description':'Revised public description','price_cents':1}).status_code==422
    result=tool(c,envelope,path,{'description':'Revised public description','faq':'Public FAQ'})
    assert result.status_code==200,result.text
    pid=result.json()['id']
    with Session(database_engine) as db: assert db.get(Listing,1).description=='Synthetic demo camera'
    human(c,database_engine,1)
    assert c.post(P+f'/seller/listing-proposals/{pid}',json={'approved':True}).status_code==403
    human(c,database_engine,2)
    assert c.post(P+f'/seller/listing-proposals/{pid}',json={'approved':True}).status_code==200
    assert c.get(P+'/seller/listing-proposals?limit=1&offset=0').json()[0]['id']==pid
    assert c.get(P+'/seller/listing-proposals?limit=1&offset=1').json()==[]
    with Session(database_engine) as db:
        assert db.get(Listing,1).description=='Revised public description'
        assert db.get(Listing,1).price_cents==30000


def test_audit_chain_is_guarded_and_reserve_changes_are_not_disclosed(raw_client,database_engine):
    c=raw_client;human(c,database_engine,2)
    assert c.put(P+'/seller/listings/1/rules',json={'reserve_cents':24123,'max_discount_percent':15,'free_shipping':True}).status_code==200
    human(c,database_engine,3)
    assert c.get(P+'/admin/audit/verify').json()['valid'] is True
    public=c.get(P+'/admin/events').json()
    assert all('reserve_cents' not in entry['details'] for entry in public)
    changes=[entry for entry in public if entry['kind']=='listing_write']
    assert changes and all(len(entry['details']['after_hash'])==64 for entry in changes)
    with Session(database_engine) as db:
        with pytest.raises(DBAPIError):
            db.execute(text("UPDATE events SET kind='tampered'"))
        db.rollback()
        with pytest.raises(DBAPIError): db.execute(text('DELETE FROM events'))
        db.rollback()
        expected=hmac.new(b'key',b'data',hashlib.sha256).hexdigest()
        assert db.execute(text("SELECT bazaar_hmac('data','key')")).scalar_one()==expected


def test_full_refund_requires_finance_and_restores_stock_once(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);oid,_=quote(c,database_engine,nid)
    deal=confirm(c,database_engine,oid);envelope=claim(c)
    assert tool(c,envelope,f'/internal/offers/{oid}/tools/accept_deal').status_code==200
    human(c,database_engine,1)
    refund=c.post(P+f'/deals/{deal["id"]}/refunds',json={'reason':'cancelled_order'}).json()
    assert c.get(P+f'/deals/{deal["id"]}/refunds').json()[0]['status']=='finance_pending'
    human(c,database_engine,5)
    assert c.get(P+f'/deals/{deal["id"]}/refunds').status_code==404
    human(c,database_engine,3)
    assert c.get(P+f'/deals/{deal["id"]}/refunds').status_code==403
    human(c,database_engine,2)
    assert c.get(P+f'/deals/{deal["id"]}/refunds').json()[0]['id']==refund['id']
    assert c.post(P+f'/finance/refunds/{refund["id"]}',json={'approved':True}).status_code==403
    human(c,database_engine,4)
    key='finance-refund-once'
    response=c.post(P+f'/finance/refunds/{refund["id"]}',json={'approved':True},headers={'Idempotency-Key':key})
    assert response.status_code==200,response.text
    assert response.json()['status']=='refunded'
    assert c.post(P+f'/finance/refunds/{refund["id"]}',json={'approved':True},headers={'Idempotency-Key':key}).json()==response.json()
    with Session(database_engine) as db: assert db.get(Listing,1).stock==1


def test_parallel_accepts_cannot_sell_one_item_twice(raw_client,database_engine,monkeypatch):
    if database_engine.dialect.name!='postgresql': pytest.skip('PostgreSQL row-lock concurrency test')
    c=raw_client
    one=start(c,database_engine);first,_=quote(c,database_engine,one)
    two=start(c,database_engine,buyer=5);second,_=quote(c,database_engine,two,buyer=5)
    confirm(c,database_engine,first);a=claim(c)
    confirm(c,database_engine,second,buyer=5);b=claim(c)
    calls=[]
    monkeypatch.setattr(ports.payment,'escrow',lambda *args: calls.append(args) or 'mock_escrowed')
    def execute(item):
        oid,envelope=item
        client=TestClient(main.app)
        response=tool(client,envelope,f'/internal/offers/{oid}/tools/accept_deal')
        client.close()
        return response.status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes=list(pool.map(execute,[(first,a),(second,b)]))
    assert sorted(outcomes)==[200,409]
    assert len(calls)==1
    with Session(database_engine) as db:
        assert db.get(Listing,1).stock==0
        assert audit.verify(db)['valid'] is True


def test_qa_requires_explicit_buyer_transition(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine)
    assert c.post(P+f'/negotiations/{nid}/messages',json={'content':'Does it include a case?'}).status_code==200
    envelope=claim(c)
    assert set(envelope['context']['allowed_tools'])=={'escalate_to_seller','update_listing'}
    assert envelope['context']['messages'][0]['content']=='Does it include a case?'
    assert tool(c,envelope,f'/internal/negotiations/{nid}/tools/make_offer',{'price_cents':27000}).status_code==403
    human(c,database_engine,1)
    assert c.post(P+f'/negotiations/{nid}/begin').status_code==200
    fresh=claim(c)
    assert tool(c,fresh,f'/internal/negotiations/{nid}/tools/make_offer',{'price_cents':27000}).status_code==200


def test_two_effect_budget_and_three_rejections_escalate(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);message(c,database_engine,nid);envelope=claim(c)
    path=f'/internal/negotiations/{nid}/tools/update_listing'
    for body in ({'faq':'One'},{'faq':'Two'}):
        assert tool(c,envelope,path,body).status_code==200
    assert tool(c,envelope,path,{'faq':'Three'}).status_code==429
    assert tool(c,envelope,path,{'faq':'Four'}).status_code==403
    assert tool(c,envelope,path,{'faq':'Five'}).status_code==403
    with Session(database_engine) as db:
        assert db.get(Negotiation,nid).state=='escalated'
        assert db.get(AgentRun,envelope['run_id']).status=='revoked'


def test_repeated_rejections_publish_one_seller_review_notice(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);message(c,database_engine,nid);envelope=claim(c)
    path=f'/internal/negotiations/{nid}/tools/make_offer'
    for price in (1,2,3,4):
        assert tool(c,envelope,path,{'price_cents':price}).status_code in (403,409,429)
    with Session(database_engine) as db:
        assert db.get(Negotiation,nid).state=='escalated'
        notices=list(db.scalars(select(Message).where(Message.negotiation_id==nid,Message.author=='system')))
        assert len(notices)==1 and 'seller for review' in notices[0].content


def test_cumulative_finance_uses_same_buyer_seller_daily_total(raw_client,database_engine):
    c=raw_client
    first=start(c,database_engine);one,_=quote(c,database_engine,first,30000)
    assert confirm(c,database_engine,one)['status']=='ready_for_acceptance'
    pending=claim(c)
    assert c.post(P+f'/internal/agent-runs/{pending["run_id"]}/complete',headers={
        'X-Harness-Key':identity.service_secrets()['harness_key']}).status_code==204
    second=start(c,database_engine,listing=2);two,_=quote(c,database_engine,second,35000)
    deal=confirm(c,database_engine,two)
    assert deal['status']=='finance_pending' and deal['finance_required'] is True
    with Session(database_engine) as db: assert db.get(BuyerConfirmation,two) is None
    human(c,database_engine,3)
    assert c.post(P+f'/finance/approvals/{deal["id"]}',json={'approved':True}).status_code==403
    human(c,database_engine,4)
    result=c.post(P+f'/finance/approvals/{deal["id"]}',json={'approved':True})
    assert result.status_code==200,result.text
    assert result.json()['terms']==deal['terms']
    envelope=claim(c)
    assert tool(c,envelope,f'/internal/offers/{two}/tools/accept_deal').status_code==200


def test_finance_cannot_approve_terms_after_rule_change(raw_client,database_engine,bundle_enabled):
    c=raw_client;nid=start(c,database_engine);oid,_=quote(c,database_engine,nid,58500,ids=[1,2])
    deal=confirm(c,database_engine,oid)
    human(c,database_engine,2)
    assert c.put(P+'/seller/listings/2/rules',json={'reserve_cents':28000,'max_discount_percent':20}).status_code==200
    human(c,database_engine,4)
    assert c.post(P+f'/finance/approvals/{deal["id"]}',json={'approved':True}).status_code==409
    with Session(database_engine) as db:
        assert db.get(BuyerConfirmation,oid) is None
        assert db.get(Listing,1).stock==1


def test_holds_reserve_without_decrement_and_expiry_releases_once(raw_client,database_engine):
    from app.services import policy_engine
    c=raw_client;nid=start(c,database_engine);oid,_=quote(c,database_engine,nid)
    message(c,database_engine,nid);envelope=claim(c)
    result=tool(c,envelope,f'/internal/offers/{oid}/tools/create_price_hold')
    assert result.status_code==200,result.text
    hid=result.json()['id']
    second=start(c,database_engine,buyer=5);other,_=quote(c,database_engine,second,buyer=5)
    human(c,database_engine,5)
    assert c.post(P+f'/offers/{other}/confirm').status_code==409
    with Session(database_engine) as db:
        assert db.get(Listing,1).stock==1
        db.get(Hold,hid).expires_at=now()-timedelta(seconds=1);db.commit()
        audit.lock_market(db);policy_engine.cleanup_holds(db);policy_engine.cleanup_holds(db);db.commit()
        assert db.get(InventoryReservation,1) is None
        assert db.get(User,1).hold_strikes==1
        assert db.get(Hold,hid).status=='expired'
        assert audit.verify(db)['valid'] is True
    assert confirm(c,database_engine,other,buyer=5)['status']=='ready_for_acceptance'


def test_new_buyer_hold_quota_and_unpaid_suspension(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);oid,_=quote(c,database_engine,nid)
    message(c,database_engine,nid);envelope=claim(c)
    assert tool(c,envelope,f'/internal/offers/{oid}/tools/create_price_hold').status_code==200
    second=start(c,database_engine,listing=2);other,_=quote(c,database_engine,second,35000)
    message(c,database_engine,second);fresh=claim(c)
    assert tool(c,fresh,f'/internal/offers/{other}/tools/create_price_hold').status_code==409
    human(c,database_engine,1)
    assert c.post(P+f'/negotiations/{nid}/cancel').status_code==200
    with Session(database_engine) as db:
        db.get(User,1).hold_strikes=3;db.commit()
    message(c,database_engine,second);fresh=claim(c)
    assert tool(c,fresh,f'/internal/offers/{other}/tools/create_price_hold').status_code==409


def test_hold_cooldown_survives_replacement(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);oid,_=quote(c,database_engine,nid)
    message(c,database_engine,nid);envelope=claim(c)
    assert tool(c,envelope,f'/internal/offers/{oid}/tools/create_price_hold').status_code==200
    advance_cooldown(database_engine,nid)
    newer,_=quote(c,database_engine,nid,28500)
    message(c,database_engine,nid);fresh=claim(c)
    assert tool(c,fresh,f'/internal/offers/{newer}/tools/create_price_hold').status_code==409


@pytest.mark.parametrize('scope,target',[('seller',2),('negotiation',1)])
def test_scoped_pause_revokes_old_run(raw_client,database_engine,scope,target):
    c=raw_client;nid=start(c,database_engine);message(c,database_engine,nid);envelope=claim(c)
    human(c,database_engine,3)
    assert c.put(P+'/admin/kill-switch',json={'scope':scope,'target_id':target,'paused':True}).status_code==200
    assert tool(c,envelope,f'/internal/negotiations/{nid}/tools/make_offer',{'price_cents':27000}).status_code==403
    human(c,database_engine,1)
    assert c.post(P+f'/negotiations/{nid}/messages',json={'content':'Hello'}).status_code==200
    c.cookies.clear()
    assert c.post(P+'/internal/agent-runs/claim',headers={'X-Harness-Key':identity.service_secrets()['harness_key']}).status_code==204


def test_retrieval_pause_is_visible_to_harness(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine)
    human(c,database_engine,3)
    assert c.put(P+'/admin/kill-switch',json={'scope':'retrieval','paused':True}).status_code==200
    message(c,database_engine,nid)
    assert claim(c)['context']['retrieval_allowed'] is False


def test_seller_takeover_revokes_agent_and_preserves_buyer_consent(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);message(c,database_engine,nid);envelope=claim(c)
    human(c,database_engine,2)
    taken=c.post(P+f'/seller/negotiations/{nid}/takeover')
    assert taken.status_code==200 and taken.json()['seller_taken_over'] is True
    assert c.post(P+f'/seller/negotiations/{nid}/messages',json={'content':'I can review this directly.'}).status_code==200
    oid=c.post(P+f'/seller/negotiations/{nid}/offers',json={'price_cents':27000}).json()['id']
    assert tool(c,envelope,f'/internal/negotiations/{nid}/tools/make_offer',{'price_cents':28500}).status_code==403
    with Session(database_engine) as db: assert db.get(Listing,1).stock==1
    assert confirm(c,database_engine,oid)['status']=='completed'
    with Session(database_engine) as db: assert db.get(Listing,1).stock==0


def test_public_view_and_database_stock_guard(database_engine,raw_client):
    with database_engine.connect() as conn:
        assert [column['name'] for column in inspect(conn).get_columns('listing_public')]==[
            'id','seller_id','title','description','faq','price_cents','stock','status','version','created_at']
        with pytest.raises(DBAPIError): conn.execute(text('UPDATE listings SET stock=-1 WHERE id=1'))


def test_human_commands_require_idempotency_and_reuse_original_result(raw_client,database_engine):
    c=raw_client;human(c,database_engine,1)
    body={'listing_id':1};path=P+'/negotiations';key='human-create-once'
    first=c.post(path,json=body,headers={'Idempotency-Key':key})
    assert c.post(path,json=body,headers={'Idempotency-Key':key}).json()==first.json()
    assert c.post(path,json={'listing_id':2},headers={'Idempotency-Key':key}).status_code==409
    assert c.post(path,json=body,headers={'Idempotency-Key':''}).status_code==422
    with Session(database_engine) as db: assert len(db.scalars(select(Negotiation)).all())==1


def test_schema_failures_count_and_unknown_tool_is_audited(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);message(c,database_engine,nid);envelope=claim(c)
    for body in ({'price_cents':'27000'},{'price_cents':True},{'price_cents':27000,'role':'admin'}):
        assert tool(c,envelope,f'/internal/negotiations/{nid}/tools/make_offer',body).status_code==422
    with Session(database_engine) as db:
        assert db.get(AgentRun,envelope['run_id']).calls==3
        assert db.get(Negotiation,nid).state=='escalated'
        before=db.scalar(select(func.count()).select_from(Event))
    assert tool(c,envelope,f'/internal/negotiations/{nid}/tools/change_reserve',{'reserve_cents':0}).status_code==404
    with Session(database_engine) as db:
        assert db.scalar(select(func.count()).select_from(Event))==before+1
        assert audit.verify(db)['valid'] is True


def test_path_only_tool_rejects_extra_fields(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);oid,_=quote(c,database_engine,nid)
    message(c,database_engine,nid);envelope=claim(c)
    assert tool(c,envelope,f'/internal/offers/{oid}/tools/create_price_hold',{'expires_in':99999}).status_code==422
    with Session(database_engine) as db: assert db.scalars(select(Hold)).all()==[]


def test_trigger_alerts_seller_on_changes_during_negotiation(raw_client,database_engine):
    from app.models import SecurityNotice
    c=raw_client;start(c,database_engine)
    human(c,database_engine,2)
    before = c.get(P + '/listings/1').json()
    updated = c.patch(P + '/seller/listings/1', json={'description': 'Updated public details'})
    assert updated.status_code == 200
    assert updated.json()['version'] == before['version'] + 1
    with Session(database_engine) as db:
        changes=db.scalars(select(Event).where(Event.kind=='listing_write')).all()
        change = next(row for row in changes if row.details['alert'] and row.details['operation'] == 'UPDATE')
        assert change.details['listing_id'] == 1
        assert change.details['actor']['id'] == 2
        assert change.details['actor']['role'] == 'seller'
        assert change.details['before_hash'] != change.details['after_hash']
        assert audit.verify(db)['valid'] is True
        assert any(row.message.startswith('Security alert:') for row in db.scalars(select(SecurityNotice).where(SecurityNotice.user_id==2)))


def test_message_and_run_rate_limits(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine)
    assert c.post(P+f'/negotiations/{nid}/begin').status_code==200
    for i in range(9):
        assert c.post(P+f'/negotiations/{nid}/messages',json={'content':f'Synthetic question {i}'}).status_code==200
    assert c.post(P+f'/negotiations/{nid}/messages',json={'content':'Too many jobs'}).status_code==429
    with Session(database_engine) as db:
        assert len(db.scalars(select(AgentRun)).all())==10
        assert len(db.scalars(select(Message).where(Message.author=='buyer')).all())==9


def test_old_token_failures_cannot_reopen_completed_negotiation(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);oid,old=quote(c,database_engine,nid)
    confirm(c,database_engine,oid);closing=claim(c)
    assert tool(c,closing,f'/internal/offers/{oid}/tools/accept_deal').status_code==200
    for i in range(3):
        assert tool(c,old,f'/internal/negotiations/{nid}/tools/make_offer',{'price_cents':27000}).status_code==403
    with Session(database_engine) as db:
        assert db.get(Negotiation,nid).state=='completed'
        assert db.get(Listing,1).stock==0


def test_market_lock_times_out_and_recovers(raw_client, database_engine):
    from fastapi import HTTPException

    if database_engine.dialect.name != 'postgresql':
        pytest.skip('PostgreSQL row-lock contention test')
    with Session(database_engine) as owner, Session(database_engine) as contender:
        audit.lock_market(owner)
        with pytest.raises(HTTPException) as blocked:
            audit.lock_market(contender)
        assert blocked.value.status_code == 409
        assert not contender.in_transaction()
        owner.rollback()
        assert audit.lock_market(contender).id == 1
