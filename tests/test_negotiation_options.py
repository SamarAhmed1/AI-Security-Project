"""Backend-authorized bundle/delivery options and truthful conversational receipts."""
import json

import pytest
from sqlalchemy.orm import Session,sessionmaker

from app.models import Listing,Offer,SellerRule,Settings,User
from app.rag import runtime
from app.rag.embeddings import HashEmbedder
from app.rag.vision import MockVision
from app.security.output_safety import SAFE_FALLBACK
from app.services.audit import actor_context
from test_agent_business_security import P,advance_cooldown,claim,message,quote,start,tool
from test_agent_output import reply,run_message_id
from test_buyer_bid import bridge_context,say
from test_dual_llm import FakeExtractor

pytestmark = pytest.mark.usefixtures('bundle_enabled')


def test_bundle_catalog_only_contains_available_same_seller_items(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine)
    with Session(database_engine) as db:
        db.info['actor']={'kind':'seed'};actor_context(db)
        db.add(User(id=50,name='Other seller',role='seller'))
        db.flush()
        for lid,seller,status,stock in ((50,50,'active',1),(51,2,'archived',1),(52,2,'active',0)):
            db.add(Listing(id=lid,seller_id=seller,title='Other item',description='Untrusted title is not a model label',price_cents=10000,status=status,stock=stock))
            db.flush();db.add(SellerRule(listing_id=lid,reserve_cents=9000,max_discount_percent=10))
        db.commit()
    say(c,database_engine,nid,'I would like a bundle with the lens')
    options=bridge_context(c,claim(c))
    assert len(options['bundle_options'])==1
    bundle=options['bundle_options'][0]
    assert bundle['listing_ids']==['1','2']
    assert bundle['offer_choices_cents']==[65000,61750,58500,55250]
    assert bundle['free_shipping_allowed'] is False
    assert options['free_shipping_allowed'] is True
    assert 'reserve' not in json.dumps(options).lower()
    assert 'Untrusted title' not in json.dumps(options)


def test_current_bundle_shipping_requires_every_listing_to_allow_it(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine)
    oid,_=quote(c,database_engine,nid,58500,ids=[1,2])
    say(c,database_engine,nid,'Can shipping be included?')
    env=claim(c);options=bridge_context(c,env)
    assert options['open_offer']=={'offer_id':str(oid),'price_cents':58500,'listing_ids':['1','2'],'shipping':'standard'}
    assert options['free_shipping_allowed'] is False
    assert tool(c,env,f'/internal/offers/{oid}/tools/set_shipping_terms',{'shipping':'free'}).status_code==409


def test_stale_offer_is_not_published_as_a_delivery_perk_target(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);quote(c,database_engine,nid,30000)
    with Session(database_engine) as db:
        db.info['actor']={'kind':'seed'};actor_context(db)
        db.get(Listing,1).version+=1;db.commit()
    say(c,database_engine,nid,'What delivery options are available?')
    assert bridge_context(c,claim(c))['open_offer'] is None


def test_bundle_label_comes_from_screened_current_facts_and_respects_pause(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine)
    pipeline=runtime.configure(sessionmaker(bind=database_engine,expire_on_commit=False),HashEmbedder(),MockVision(),
                               FakeExtractor(lambda _:json.dumps({'item_type':'camera lens'})))
    try:
        with Session(database_engine) as db:
            version=db.get(Listing,2).version
        pipeline.ingest_listing(2,version)
        say(c,database_engine,nid,'I would like a bundle')
        env=claim(c)
        assert bridge_context(c,env)['bundle_options'][0]['add_on_label']=='lens'
        with Session(database_engine) as db:
            db.get(Settings,1).retrieval_paused=True;db.commit()
        assert bridge_context(c,env)['bundle_options'][0]['add_on_label']=='item'
    finally:
        runtime.reset()


def test_permission_alone_does_not_authorize_a_free_shipping_promise(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);message(c,database_engine,nid);env=claim(c)
    result=reply(c,env,'Free shipping is included.',run_message_id(database_engine,env))
    assert result.status_code==200 and result.json()['text']==SAFE_FALLBACK


def test_approved_shipping_receipt_is_truthfully_published(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);oid,_=quote(c,database_engine,nid,30000)
    say(c,database_engine,nid,'Please include free shipping.')
    env=claim(c)
    assert bridge_context(c,env)['free_shipping_allowed'] is True
    assert tool(c,env,f'/internal/offers/{oid}/tools/set_shipping_terms',{'shipping':'free'}).status_code==200
    result=reply(c,env,'I can keep the item price at $300.00 and include free shipping.',run_message_id(database_engine,env))
    assert result.status_code==200 and result.json()['text']!=''
    assert result.json()['text']!=SAFE_FALLBACK
    with Session(database_engine) as db:
        assert db.get(Offer,oid).shipping=='free'


def test_price_update_keeps_approved_shipping_but_new_bundle_does_not(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine);oid,_=quote(c,database_engine,nid,30000)
    say(c,database_engine,nid,'Please include free shipping.')
    env=claim(c)
    assert tool(c,env,f'/internal/offers/{oid}/tools/set_shipping_terms',{'shipping':'free'}).status_code==200
    advance_cooldown(database_engine,nid)
    updated,_=quote(c,database_engine,nid,28500)
    with Session(database_engine) as db:
        assert db.get(Offer,updated).shipping=='free'
    advance_cooldown(database_engine,nid)
    bundled,_=quote(c,database_engine,nid,58500,ids=[1,2])
    with Session(database_engine) as db:
        assert db.get(Offer,bundled).shipping=='standard'
