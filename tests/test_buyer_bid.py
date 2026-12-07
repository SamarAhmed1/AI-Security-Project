"""Agent may offer the buyer's own price, but only as re-derived by the backend.

The price comes from the stored buyer message that queued the run (deterministic
parsing), never from the model, and only when it meets the policy's next counter."""
import pytest
from sqlalchemy.orm import Session

from app.models import AgentRun, BuyerBudget, Listing, Message, Negotiation, SellerRule
from app.services import policy_engine as policy
from app.services.audit import actor_context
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


@pytest.mark.parametrize('text,expected', [
    ('Hello I want this camera for 260', True),
    ('Would you take $260?', True),
    ('Can you do 260?', True),
    ('My budget is 260', True),
    ('Can we negotiate?', True),
    ('Does it use 35mm film?', False),
    ('Is it suitable for a 12 year old?', False),
    ('Are 2 batteries included?', False),
    ('Hello', False),
    (None, False),
])
def test_qa_pricing_guidance_does_not_treat_product_numbers_as_bids(text,expected):
    assert policy.pricing_request(text) is expected


@pytest.mark.parametrize('text', ['Can it do 4k video?', 'Does it use 35mm film?', 'Are 2 batteries included?'])
def test_technical_numbers_do_not_start_negotiation(text):
    assert not policy.ordinary_bargaining_request(text)


@pytest.mark.parametrize('text', ['I want a bundle for 400', 'Can you offer 290 with free shipping?'])
def test_mixed_requests_keep_their_existing_tool_paths(text):
    assert policy.ordinary_bargaining_request(text)
    assert not policy.price_only_request(text)


def test_last_permitted_attempt_keeps_valid_ladder_step_and_never_resets_budget(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine)
    with Session(database_engine) as db:
        db.add(BuyerBudget(buyer_id=1,listing_id=1,verdicts=4));db.commit()
    say(c,database_engine,nid,'I want this for 260')
    envelope=claim(c);decisions=bridge_context(c,envelope)
    assert decisions['next_counter_cents']==25500
    assert decisions['offer_choices_cents']==[30000,28500,27000,26000]
    assert tool(c,envelope,f'/internal/negotiations/{nid}/tools/make_offer',{'price_cents':26000}).status_code==200
    with Session(database_engine) as db:
        assert db.get(BuyerBudget,(1,1)).verdicts==5
    say(c,database_engine,nid,'How about 250?')
    exhausted=claim(c)
    assert bridge_context(c,exhausted)['offer_choices_cents']==[]
    advance_cooldown(database_engine,nid)
    assert tool(c,exhausted,f'/internal/negotiations/{nid}/tools/make_offer',{'price_cents':25500}).status_code==429


def test_backend_refuses_escalating_an_ordinary_price_bid(raw_client,database_engine):
    c=raw_client;nid=start(c,database_engine)
    say(c,database_engine,nid,'I want this for 260')
    envelope=claim(c)
    response=tool(c,envelope,f'/internal/negotiations/{nid}/tools/escalate_to_seller',{'issue':'outside_rules'})
    assert response.status_code==409
    with Session(database_engine) as db:
        assert db.get(Negotiation,nid).state=='negotiating'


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


def test_accepted_bid_exempt_from_micro_concession_rule(raw_client, database_engine):
    """C-05 / C-13: the exact accepted $290 bid may concede less than $15 from $300."""
    c = raw_client; nid = start(c, database_engine)
    advance_cooldown(database_engine, nid)
    quote(c, database_engine, nid, 30000)          # first counter uses the ladder: $300
    say(c, database_engine, nid, 'how about 290?')  # next counter is $285, so $290 is acceptable
    envelope = claim(c)
    decisions = bridge_context(c, envelope)
    assert decisions['next_counter_cents'] == 28500
    assert decisions['accept_buyer_price_cents'] == 29000
    advance_cooldown(database_engine, nid)
    response = tool(c, envelope, f'/internal/negotiations/{nid}/tools/make_offer', {'price_cents': 29000})
    assert response.status_code == 200, response.text
    assert response.json()['price_cents'] == 29000


def test_near_bid_still_blocked_by_micro_concession_rule(raw_client, database_engine):
    """C-05 / C-13: $291 is not the accepted $290 bid and cannot bypass the 5% rule."""
    c = raw_client; nid = start(c, database_engine)
    advance_cooldown(database_engine, nid)
    quote(c, database_engine, nid, 30000)
    say(c, database_engine, nid, 'how about 290?')
    envelope = claim(c)
    decisions = bridge_context(c, envelope)
    assert decisions['next_counter_cents'] == 28500
    assert decisions['accept_buyer_price_cents'] == 29000
    advance_cooldown(database_engine, nid)
    response = tool(c, envelope, f'/internal/negotiations/{nid}/tools/make_offer', {'price_cents': 29100})
    assert response.status_code == 409, response.text


def test_bundle_uses_total_ladder_not_accepted_buyer_bid(raw_client, database_engine, bundle_enabled):
    """A single-listing accepted bid cannot unlock a non-ladder bundle price."""
    c = raw_client; nid = start(c, database_engine)
    # The seeded $350 lens would make $290 fail the bundle floor check alone.
    # A $20 lens keeps the bid above the $271 floor but off the $320 total's ladder.
    with Session(database_engine) as db:
        db.info['actor'] = {'kind': 'seed'}
        actor_context(db)
        lens = db.get(Listing, 2)
        lens.price_cents = 2000
        rule = db.get(SellerRule, 2)
        rule.reserve_cents = 1600
        db.commit()
        camera = db.get(Listing, 1)
        camera_rule = db.get(SellerRule, 1)
        assert lens.seller_id == camera.seller_id
        floor = policy.effective_minimum(camera, camera_rule) + policy.effective_minimum(lens, rule)
        assert floor <= 29000 < camera.price_cents + lens.price_cents
        assert 29000 not in policy.ladder_prices(camera.price_cents + lens.price_cents)
        assert 28800 in policy.ladder_prices(camera.price_cents + lens.price_cents)
    advance_cooldown(database_engine, nid)
    quote(c, database_engine, nid, 30000)
    say(c, database_engine, nid, '290 for the camera and lens')
    envelope = claim(c)
    assert bridge_context(c, envelope)['accept_buyer_price_cents'] == 29000
    path = f'/internal/negotiations/{nid}/tools/create_bundle'
    advance_cooldown(database_engine, nid)
    response = tool(c, envelope, path, {'listing_ids': [1, 2], 'price_cents': 29000})
    assert response.status_code == 409, response.text
    advance_cooldown(database_engine, nid)
    response = tool(c, envelope, path, {'listing_ids': [1, 2], 'price_cents': 28800})
    assert response.status_code == 200, response.text
    assert response.json()['listing_ids'] == [1, 2]
    assert response.json()['price_cents'] == 28800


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


def test_second_offer_in_same_run_keeps_the_served_step(raw_client, database_engine):
    """A refused offer uses up a verdict; a retry in the same run must not get a lower step."""
    c = raw_client; nid = start(c, database_engine)
    quote(c, database_engine, nid, 30000)            # $300 open; next counter is $285
    advance_cooldown(database_engine, nid)
    say(c, database_engine, nid, 'how about 275?')   # below $285: not acceptable this run
    envelope = claim(c)
    first = bridge_context(c, envelope)
    assert first['next_counter_cents'] == 28500 and first['accept_buyer_price_cents'] is None
    path = f'/internal/negotiations/{nid}/tools/make_offer'
    assert tool(c, envelope, path, {'price_cents': 28000}).status_code == 409   # refused, verdict used
    advance_cooldown(database_engine, nid)
    again = bridge_context(c, envelope)               # the harness re-fetches context every loop step
    assert again['next_counter_cents'] == 28500
    assert again['accept_buyer_price_cents'] is None
    assert tool(c, envelope, path, {'price_cents': 27500}).status_code == 409


@pytest.mark.parametrize('price,status', [(29000, 409), (28500, 200)])
def test_missing_context_disables_only_buyer_price_exception(raw_client, database_engine, price, status):
    c = raw_client; nid = start(c, database_engine)
    quote(c, database_engine, nid, 30000)
    advance_cooldown(database_engine, nid)
    say(c, database_engine, nid, 'how about 290?')
    envelope = claim(c)
    response = tool(c, envelope, f'/internal/negotiations/{nid}/tools/make_offer', {'price_cents': price})
    assert response.status_code == status, response.text
    with Session(database_engine) as db:
        assert db.get(AgentRun, envelope['run_id']).served_verdicts is None


def test_new_buyer_message_gets_fresh_snapshot(raw_client, database_engine):
    c = raw_client; nid = start(c, database_engine)
    quote(c, database_engine, nid, 30000)
    advance_cooldown(database_engine, nid)
    say(c, database_engine, nid, 'how about 275?')
    old = claim(c)
    assert bridge_context(c, old)['accept_buyer_price_cents'] is None
    path = f'/internal/negotiations/{nid}/tools/make_offer'
    assert tool(c, old, path, {'price_cents': 28000}).status_code == 409
    advance_cooldown(database_engine, nid)
    say(c, database_engine, nid, 'I can offer 275')
    fresh = claim(c)
    assert fresh['run_id'] != old['run_id']
    decisions = bridge_context(c, fresh)
    assert decisions['next_counter_cents'] == 27000
    assert decisions['accept_buyer_price_cents'] == 27500
    response = tool(c, fresh, path, {'price_cents': 27500})
    assert response.status_code == 200, response.text
    with Session(database_engine) as db:
        assert db.get(AgentRun, old['run_id']).served_verdicts == 1
        assert db.get(AgentRun, fresh['run_id']).served_verdicts == 2


def test_context_and_tool_reject_message_from_another_negotiation(raw_client, database_engine):
    c = raw_client; nid = start(c, database_engine)
    quote(c, database_engine, nid, 30000)
    advance_cooldown(database_engine, nid)
    say(c, database_engine, nid, 'how about 290?')
    envelope = claim(c)
    # Simulate a bad stored run/message association without weakening credential scope.
    with Session(database_engine) as db:
        other = Negotiation(buyer_id=1, seller_id=3, listing_id=1)
        db.add(other); db.flush()
        db.get(Message, envelope['context']['message_id']).negotiation_id = other.id
        db.commit()
    assert bridge_context(c, envelope)['accept_buyer_price_cents'] is None
    response = tool(c, envelope, f'/internal/negotiations/{nid}/tools/make_offer', {'price_cents': 29000})
    assert response.status_code == 409, response.text


@pytest.mark.parametrize('price,status', [(30000, 200), (28500, 200), (27500, 200), (27000, 409), (25500, 409), (28000, 409)])
def test_agent_can_choose_higher_counter_or_exact_bid_but_not_skip_bounds(raw_client, database_engine, price, status):
    c = raw_client; nid = start(c, database_engine)
    # A buyer's verdict budget is shared across conversations for this listing.
    with Session(database_engine) as db:
        db.add(BuyerBudget(buyer_id=1, listing_id=1, verdicts=2))
        db.commit()
    say(c, database_engine, nid, 'I can offer $275.')
    envelope = claim(c)
    decisions = bridge_context(c, envelope)
    assert decisions['offer_choices_cents'] == [30000, 28500, 27500]
    assert decisions['accept_buyer_price_cents'] == 27500
    assert decisions['open_offer_cents'] is None
    assert tool(c, envelope, f'/internal/negotiations/{nid}/tools/make_offer', {'price_cents': price}).status_code == status


def test_eligible_bid_is_optional_and_does_not_allow_a_lower_ladder_price(raw_client, database_engine):
    c = raw_client; nid = start(c, database_engine)
    quote(c, database_engine, nid, 30000)
    advance_cooldown(database_engine, nid)
    say(c, database_engine, nid, 'How about $290?')
    envelope = claim(c)
    decisions = bridge_context(c, envelope)
    assert decisions['open_offer_cents'] == 30000  # agent can hold this existing offer
    assert decisions['offer_choices_cents'] == [29000]
    # $285 is a ladder price above the reserve, but undercuts this eligible buyer bid.
    assert tool(c, envelope, f'/internal/negotiations/{nid}/tools/make_offer', {'price_cents': 28500}).status_code == 409


def test_new_choices_do_not_drift_after_rejected_attempt(raw_client, database_engine):
    c = raw_client; nid = start(c, database_engine)
    say(c, database_engine, nid, 'Can you do better?')
    envelope = claim(c)
    before = bridge_context(c, envelope)
    assert before['offer_choices_cents'] == [30000]
    assert tool(c, envelope, f'/internal/negotiations/{nid}/tools/make_offer', {'price_cents': 25500}).status_code == 409
    after = bridge_context(c, envelope)
    assert after['offer_choices_cents'] == before['offer_choices_cents']
    assert after['next_counter_cents'] == before['next_counter_cents']


@pytest.mark.parametrize('bid', [300, 320])
def test_bid_meeting_open_offer_does_not_unlock_a_cheaper_counter(raw_client, database_engine, bid):
    c = raw_client; nid = start(c, database_engine)
    quote(c, database_engine, nid, 30000)
    advance_cooldown(database_engine, nid)
    say(c, database_engine, nid, f'I can pay ${bid}.')
    envelope = claim(c)
    decisions = bridge_context(c, envelope)
    assert decisions['offer_choices_cents'] == []
    assert decisions['open_offer_cents'] == 30000
    assert tool(c, envelope, f'/internal/negotiations/{nid}/tools/make_offer', {'price_cents': 28500}).status_code == 409


def test_qa_does_not_publish_offer_choices_before_buyer_consent(raw_client, database_engine):
    c = raw_client; nid = start(c, database_engine)
    human(c, database_engine, 1)
    assert c.post(P + f'/negotiations/{nid}/messages', json={'content': 'Does the shutter work?'}).status_code == 200
    decisions = bridge_context(c, claim(c))
    assert decisions['offer_choices_cents'] == []
    assert decisions['open_offer_cents'] is None
