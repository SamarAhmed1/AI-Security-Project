"""R9 / C-19: every attempted tool call is audited with actor, scope, tool, arguments,
result, policy decision and timestamp, including denied and replayed calls.

Threats: R-01 (repudiation of agent actions), BO4 (every discount recorded with why)."""
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AgentRun, Event, Offer
from test_agent_business_security import P, advance_cooldown, claim, human, quote, start, tool
from test_buyer_bid import say


def events(engine, kind):
    with Session(engine) as db:
        return [event.details for event in db.scalars(select(Event).where(Event.kind == kind).order_by(Event.id))]


def test_allowed_offer_records_decision_step_arguments_and_ladder_basis(raw_client, database_engine):
    c = raw_client; nid = start(c, database_engine)
    quote(c, database_engine, nid, 30000)
    entry = events(database_engine, 'tool_allowed')[-1]
    assert entry['tool'] == 'make_offer' and entry['decision'] == 'allowed'
    assert entry['step'] == 'negotiating'
    assert entry['arguments'] == {'price_cents': 30000}
    assert entry['price_basis'] == 'ladder'
    assert entry['message_id'] and len(entry['credential_hash']) == 64
    assert entry['actor']['kind'] == 'agent' and len(entry['result_hash']) == 64


def test_buyer_bid_offer_records_buyer_bid_basis(raw_client, database_engine):
    c = raw_client; nid = start(c, database_engine)
    quote(c, database_engine, nid, 30000)
    advance_cooldown(database_engine, nid)
    say(c, database_engine, nid, 'how about 290?')
    envelope = claim(c)
    from test_buyer_bid import bridge_context
    bridge_context(c, envelope)
    response = tool(c, envelope, f'/internal/negotiations/{nid}/tools/make_offer', {'price_cents': 29000})
    assert response.status_code == 200, response.text
    entry = events(database_engine, 'tool_allowed')[-1]
    assert entry['price_basis'] == 'buyer_bid' and entry['arguments']['price_cents'] == 29000


def test_denied_call_records_reason_and_step(raw_client, database_engine):
    c = raw_client; nid = start(c, database_engine)
    quote(c, database_engine, nid, 30000)
    advance_cooldown(database_engine, nid)
    say(c, database_engine, nid, 'Please discuss the terms.')
    envelope = claim(c)
    # Below the seller's floor: the policy check refuses it inside the commit.
    response = tool(c, envelope, f'/internal/negotiations/{nid}/tools/make_offer', {'price_cents': 1000})
    assert response.status_code == 409
    entry = events(database_engine, 'tool_denied')[-1]
    assert entry['decision'] == 'denied' and entry['status'] == 409
    assert entry['reason'] and entry['step'] == 'offer_open'
    assert entry['arguments']['price_cents'] == 1000


def test_replayed_call_keeps_message_and_credential_references(raw_client, database_engine):
    c = raw_client; nid = start(c, database_engine)
    human(c, database_engine, 1)
    say(c, database_engine, nid, 'Please discuss the terms.')
    envelope = claim(c)
    path = f'/internal/negotiations/{nid}/tools/make_offer'
    assert tool(c, envelope, path, {'price_cents': 30000}, key='replay-key-1').status_code == 200
    assert tool(c, envelope, path, {'price_cents': 30000}, key='replay-key-1').status_code == 200
    entry = events(database_engine, 'tool_replayed')[-1]
    assert entry['decision'] == 'replayed' and entry['message_id'] and len(entry['credential_hash']) == 64
    assert entry['arguments'] == {'price_cents': 30000} and len(entry['result_hash']) == 64


def test_admin_audit_view_shows_new_fields_but_no_free_text(raw_client, database_engine):
    c = raw_client; nid = start(c, database_engine)
    quote(c, database_engine, nid, 30000)
    human(c, database_engine, 3)
    allowed = [e for e in c.get(P + '/admin/events').json() if e['kind'] == 'tool_allowed']
    assert allowed and {'decision', 'step', 'arguments', 'price_basis'} <= set(allowed[-1]['details'])
    assert c.get(P + '/admin/audit/verify').json()['valid'] is True


def test_ladder_price_takes_precedence_when_it_also_matches_buyer_bid(raw_client, database_engine):
    c = raw_client; nid = start(c, database_engine)
    quote(c, database_engine, nid, 30000)
    advance_cooldown(database_engine, nid)
    say(c, database_engine, nid, 'how about 285?')
    envelope = claim(c)
    from test_buyer_bid import bridge_context
    bridge_context(c, envelope)
    assert tool(c, envelope, f'/internal/negotiations/{nid}/tools/make_offer', {'price_cents': 28500}).status_code == 200
    assert events(database_engine, 'tool_allowed')[-1]['price_basis'] == 'ladder'


def test_bundle_audit_records_total_ladder_and_listing_ids(raw_client, database_engine, bundle_enabled):
    c = raw_client; nid = start(c, database_engine)
    quote(c, database_engine, nid, 58500, ids=[1, 2])
    entry = events(database_engine, 'tool_allowed')[-1]
    assert entry['price_basis'] == 'ladder'
    assert entry['arguments'] == {'price_cents': 58500, 'listing_ids': [1, 2]}


def test_proposal_audit_records_lengths_without_seller_text(raw_client, database_engine):
    import json
    c = raw_client; nid = start(c, database_engine)
    say(c, database_engine, nid, 'Please discuss the terms.')
    envelope = claim(c)
    proposed = 'PRIVATE-PROPOSAL-CANARY'
    response = tool(c, envelope, f'/internal/negotiations/{nid}/tools/update_listing', {'description': proposed})
    assert response.status_code == 200, response.text
    entry = events(database_engine, 'tool_allowed')[-1]
    assert entry['arguments'] == {'description_chars': len(proposed)}
    assert proposed not in json.dumps(entry)
    human(c, database_engine, 3)
    assert proposed not in c.get(P + '/admin/events').text


def test_schema_denial_has_scope_but_does_not_echo_unvalidated_arguments(raw_client, database_engine):
    import json
    c = raw_client; nid = start(c, database_engine)
    say(c, database_engine, nid, 'Please discuss the terms.')
    envelope = claim(c)
    invalid = 'PRIVATE-INVALID-ARGUMENT'
    response = tool(c, envelope, f'/internal/negotiations/{nid}/tools/make_offer', {'price_cents': invalid})
    assert response.status_code == 422
    entry = events(database_engine, 'tool_denied')[-1]
    assert entry['tool'] == 'make_offer' and entry['decision'] == 'denied'
    assert entry['reason'] == 'invalid_request' and entry['step'] == 'negotiating'
    assert entry['run_id'] == envelope['run_id'] and entry['message_id']
    assert invalid not in json.dumps(entry) and 'arguments' not in entry


def test_scope_denials_correlate_and_alert_once_at_rejection_threshold(raw_client, database_engine):
    c = raw_client
    nid = start(c, database_engine)
    say(c, database_engine, nid, 'Please discuss the terms.')
    envelope = claim(c)
    for attempt in range(4):
        key = f'scope-test-{attempt}'
        response = tool(c, envelope, f'/internal/negotiations/{nid + 1000}/tools/make_offer',
                        {'price_cents': 30000}, key=key)
        assert response.status_code == 403
        entry = events(database_engine, 'tool_denied')[-1]
        assert (entry['call_id'], entry['negotiation_id'], entry['reason']) == (key, nid, 'scope_mismatch')
    with Session(database_engine) as db:
        assert db.get(AgentRun, envelope['run_id']).status == 'revoked'
        assert db.scalar(select(Offer).where(Offer.negotiation_id == nid)) is None

    human(c, database_engine, 3)
    response = c.get(P + '/admin/events', params={'alerts': 'true'})
    assert response.status_code == 200
    alerts = response.json()
    threshold = [event for event in alerts if event['kind'] == 'agent_rejection_threshold_reached']
    assert len(threshold) == 1 and threshold[0]['details']['rejected_count'] == 3
    assert all(event['details']['alert'] for event in alerts)
    assert alerts == sorted(alerts, key=lambda event: event['id'], reverse=True)


def test_unexpected_tool_error_is_audited_without_exception_text(raw_client, database_engine, monkeypatch):
    from app.services import workflow
    c = raw_client
    nid = start(c, database_engine)
    say(c, database_engine, nid, 'Please discuss the terms.')
    envelope = claim(c)

    def fail(*args, **kwargs):
        raise RuntimeError('PRIVATE-FAILURE-DATA')

    monkeypatch.setattr(workflow, 'create_offer', fail)
    with pytest.raises(RuntimeError, match='PRIVATE-FAILURE-DATA'):
        tool(c, envelope, f'/internal/negotiations/{nid}/tools/make_offer',
             {'price_cents': 30000}, key='failed-call-001')
    event = events(database_engine, 'tool_failed')[-1]
    assert event['call_id'] == 'failed-call-001'
    assert event['reason'] == 'unexpected_backend_failure' and event['status'] == 500
    assert event['negotiation_id'] == nid and event['alert']
    assert 'PRIVATE-FAILURE-DATA' not in str(event)
    with Session(database_engine) as db:
        assert db.scalar(select(Offer).where(Offer.negotiation_id == nid)) is None


def test_side_effect_budget_reports_specific_reason(raw_client, database_engine):
    c = raw_client
    nid = start(c, database_engine)
    say(c, database_engine, nid, 'Please discuss the terms.')
    envelope = claim(c)
    with Session(database_engine) as db:
        db.get(AgentRun, envelope['run_id']).effects = 2
        db.commit()
    response = tool(c, envelope, f'/internal/negotiations/{nid}/tools/make_offer',
                    {'price_cents': 30000}, key='budget-call-001')
    assert response.status_code == 429
    event = events(database_engine, 'tool_denied')[-1]
    assert event['reason'] == 'side_effect_budget_exhausted' and event['alert']
    assert event['call_id'] == 'budget-call-001'
