"""Seller opt-in is required for every bundle component, including direct calls."""
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Event, SellerRule
from app.services.audit import actor_context
from test_agent_business_security import P, claim, human, quote, start, tool
from test_buyer_bid import bridge_context, say


def opt_in(engine, ids):
    with Session(engine) as db:
        db.info['actor'] = {'kind': 'seed'}
        actor_context(db)
        for lid in ids:
            db.get(SellerRule, lid).allow_bundles = True
        db.commit()


@pytest.mark.parametrize('enabled', [[], [1], [2]])
def test_every_bundle_item_must_opt_in(raw_client, database_engine, enabled):
    c = raw_client
    opt_in(database_engine, enabled)
    nid = start(c, database_engine)
    say(c, database_engine, nid, 'Please bundle the camera and lens')
    env = claim(c)
    assert bridge_context(c, env)['bundle_options'] == []
    assert tool(c, env, f'/internal/negotiations/{nid}/tools/create_bundle',
                {'listing_ids': [1, 2], 'price_cents': 58500}).status_code == 409


def test_opt_in_allows_bundle_and_revocation_blocks_confirmation(raw_client, database_engine):
    c = raw_client
    opt_in(database_engine, [1, 2])
    nid = start(c, database_engine)
    oid, _ = quote(c, database_engine, nid, 58500, ids=[1, 2])
    human(c, database_engine, 2)
    result = c.put(P + '/seller/listings/2/rules', json={
        'reserve_cents': 28000, 'max_discount_percent': 20, 'allow_bundles': False})
    assert result.status_code == 200
    human(c, database_engine, 1)
    assert c.post(P + f'/offers/{oid}/confirm').status_code == 409


def test_rules_default_off_and_bundle_flag_is_private_and_audited(raw_client, database_engine):
    c = raw_client
    human(c, database_engine, 2)
    before = c.get(P + '/seller/listings/1/rules').json()
    assert before['allow_bundles'] is False
    response = c.put(P + '/seller/listings/1/rules', json={**{k: before[k] for k in
        ('reserve_cents', 'max_discount_percent', 'free_shipping')}, 'allow_bundles': True})
    assert response.status_code == 200
    assert response.json()['version'] == before['version'] + 1
    assert response.json()['allow_bundles'] is True
    with Session(database_engine) as db:
        entry = db.scalar(select(Event).where(Event.kind == 'listing_write').order_by(Event.id.desc()))
        assert entry.details['before_hash'] != entry.details['after_hash']
    human(c, database_engine, 1)
    assert 'allow_bundles' not in c.get(P + '/listings/1').json()
    assert c.get(P + '/seller/listings/1/rules').status_code == 403


def test_single_item_offer_still_works_with_bundle_permission_off(raw_client, database_engine):
    nid = start(raw_client, database_engine)
    quote(raw_client, database_engine, nid, 30000)


def test_seller_direct_offer_also_requires_bundle_opt_in(raw_client, database_engine):
    c = raw_client
    nid = start(c, database_engine)
    human(c, database_engine, 2)
    assert c.post(P + f'/seller/negotiations/{nid}/takeover').status_code == 200
    assert c.post(P + f'/seller/negotiations/{nid}/offers', json={
        'listing_ids': [1, 2], 'price_cents': 58500}).status_code == 409
