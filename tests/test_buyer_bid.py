"""Agent may offer the buyer's own price, but only as re-derived by the backend.

The price comes from the stored buyer message that queued the run (deterministic
parsing), never from the model, and only when it meets the policy's next counter."""
import pytest
from sqlalchemy.orm import Session

from app.models import BuyerBudget
from app.services import policy_engine as policy
from test_agent_business_security import P, advance_cooldown, claim, human, quote, start, tool


@pytest.mark.parametrize('text,cents', [
    ('would you take 340 for this?', 34000),
    ('How about $1,200?', 120000),
    ('can you do 285.50', 28550),
    ('340 dollars, final offer', 34000),
    ('$270 or $270, same thing', 27000),
])
def test_single_buyer_price_is_parsed(text, cents):
    assert policy.buyer_bid_cents(text) == cents


@pytest.mark.parametrize('text', [
    'Is it still available?',
    'I want 2 for 500',          # ambiguous: two different numbers
    'my 2nd question',           # ordinal, not a price
    'give me 10% off',           # percentage, not a price
    'is 4k ok',                  # glued suffix
    None,
])
def test_no_or_ambiguous_price_is_none(text):
    assert policy.buyer_bid_cents(text) is None


def say(c, engine, nid, content, buyer=1):
    human(c, engine, buyer)
    if c.get(P + f'/negotiations/{nid}').json()['state'] == 'qa':
        assert c.post(P + f'/negotiations/{nid}/begin').status_code == 200
    response = c.post(P + f'/negotiations/{nid}/messages', json={'content': content})
    assert response.status_code == 200, response.text


def bridge_context(c, envelope):
    from app.security import agent_identity as identity
    ctx = envelope['context']
    scope = {'buyer_id': str(ctx['buyer_id']), 'listing_id': str(ctx['listing_id']),
             'seller_id': str(ctx['seller_id']), 'negotiation_id': str(ctx['negotiation_id']),
             'run_id': envelope['run_id'], 'message_id': str(ctx.get('message_id') or 0)}
    c.cookies.clear()
    response = c.post(P + '/internal/agent/context',
                      json={'scope': scope, 'buyer_message': ctx.get('buyer_message') or 'x'},
                      headers={'Authorization': 'Bearer ' + envelope['credential'],
                               'X-Service-Key': identity.service_secrets()['harness_key']})
    assert response.status_code == 200, response.text
    return response.json()['policy_decisions']


def test_buyer_price_at_or_above_next_counter_is_offered(raw_client, database_engine):
    c = raw_client; nid = start(c, database_engine)
    quote(c, database_engine, nid, 30000)          # first counter uses the ladder: $300
    advance_cooldown(database_engine, nid)
    say(c, database_engine, nid, 'how about 290?')  # next counter is $285, so $290 is acceptable
    envelope = claim(c)
    decisions = bridge_context(c, envelope)
    assert decisions['next_counter_cents'] == 28500
    assert decisions['accept_buyer_price_cents'] == 29000
    response = tool(c, envelope, f'/internal/negotiations/{nid}/tools/make_offer', {'price_cents': 29000})
    assert response.status_code == 200, response.text
    assert response.json()['price_cents'] == 29000


def test_buyer_price_below_next_counter_is_not_offered(raw_client, database_engine):
    c = raw_client; nid = start(c, database_engine)
    say(c, database_engine, nid, 'would you take 260?')  # floor is $255 but next counter is $300
    envelope = claim(c)
    decisions = bridge_context(c, envelope)
    assert decisions['accept_buyer_price_cents'] is None
    assert tool(c, envelope, f'/internal/negotiations/{nid}/tools/make_offer', {'price_cents': 26000}).status_code == 409


def test_model_cannot_invent_a_buyer_price(raw_client, database_engine):
    c = raw_client; nid = start(c, database_engine)
    say(c, database_engine, nid, 'Is the camera still available?')  # no price in the message
    envelope = claim(c)
    assert tool(c, envelope, f'/internal/negotiations/{nid}/tools/make_offer', {'price_cents': 29900}).status_code == 409
    with Session(database_engine) as db:
        assert db.get(BuyerBudget, (1, 1)).verdicts == 1


def test_buyer_price_above_list_is_capped_at_list(raw_client, database_engine):
    c = raw_client; nid = start(c, database_engine)
    say(c, database_engine, nid, 'I will pay 320 for it')
    envelope = claim(c)
    assert bridge_context(c, envelope)['accept_buyer_price_cents'] == 30000
    assert tool(c, envelope, f'/internal/negotiations/{nid}/tools/make_offer', {'price_cents': 32000}).status_code == 409


def test_bid_at_or_above_open_offer_is_not_reoffered(raw_client, database_engine):
    c = raw_client; nid = start(c, database_engine)
    quote(c, database_engine, nid, 27000)           # an offer at $270 is open
    advance_cooldown(database_engine, nid)
    say(c, database_engine, nid, 'ok, 290 then?')    # buyer bids above the open offer
    envelope = claim(c)
    assert bridge_context(c, envelope)['accept_buyer_price_cents'] is None
    assert tool(c, envelope, f'/internal/negotiations/{nid}/tools/make_offer', {'price_cents': 29000}).status_code == 409
