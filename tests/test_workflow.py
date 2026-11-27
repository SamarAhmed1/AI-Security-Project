import pytest

from app.integrations import ports


def test_workflow(client):
    c = client
    p='/api/v1'
    assert len(c.get(p+'/listings').json())==2
    n=c.post(p+'/negotiations',json={'buyer_id':1,'listing_id':1}).json()['id']
    reply = c.post(p+f'/negotiations/{n}/messages',json={'content':'Hello'})
    assert reply.status_code == 200
    assert reply.json()['author'] == 'agent_mock'
    assert reply.json()['negotiation_id'] == n
    history = c.get(p+f'/negotiations/{n}/messages').json()
    assert [(m['author'], m['content']) for m in history] == [
        ('buyer', 'Hello'),
        ('agent_mock', 'Development placeholder: agent is not connected.'),
    ]
    o=c.post(p+f'/internal/negotiations/{n}/tools/make_offer',json={'price_cents':27000}).json()['id']
    assert c.post(p+f'/internal/offers/{o}/tools/accept_deal').status_code==409
    assert c.post(p+f'/offers/{o}/confirm').status_code==200
    d=c.post(p+f'/internal/offers/{o}/tools/accept_deal').json()['id']
    assert c.post(p+f'/dev/deals/{d}/pay').json()['status']=='completed'
    assert c.get(p+'/listings/1').json()['stock']==0

def test_finance(client):
    c = client
    p='/api/v1'; n=c.post(p+'/negotiations',json={'buyer_id':1,'listing_id':1}).json()['id']
    o=c.post(p+f'/internal/negotiations/{n}/tools/create_bundle',json={'price_cents':60000,'listing_ids':[1,2]}).json()['id']
    c.post(p+f'/offers/{o}/confirm'); d=c.post(p+f'/internal/offers/{o}/tools/accept_deal').json()['id']
    assert c.post(p+f'/dev/deals/{d}/pay').status_code==409
    assert c.post(p+f'/finance/approvals/{d}',json={'approved':True}).status_code==200
    assert c.post(p+f'/dev/deals/{d}/pay').json()['status']=='completed'




def start_negotiation(client, buyer_id=1, listing_id=1):
    response = client.post('/api/v1/negotiations', json={'buyer_id': buyer_id, 'listing_id': listing_id})
    assert response.status_code == 201
    return response.json()['id']


def make_offer(client, nid, price=27000):
    response = client.post(f'/api/v1/internal/negotiations/{nid}/tools/make_offer',
                           json={'price_cents': price})
    assert response.status_code == 200
    return response.json()['id']


def confirmed_deal(client, nid, price=27000):
    oid = make_offer(client, nid, price)
    assert client.post(f'/api/v1/offers/{oid}/confirm').status_code == 200
    response = client.post(f'/api/v1/internal/offers/{oid}/tools/accept_deal')
    assert response.status_code == 200
    return oid, response.json()['id']


def test_negotiation_discovery_and_history(client):
    first = start_negotiation(client)
    second = start_negotiation(client, buyer_id=5, listing_id=2)
    assert [n['id'] for n in client.get('/api/v1/negotiations?buyer_id=1').json()] == [first]
    assert [n['id'] for n in client.get('/api/v1/negotiations?buyer_id=5&listing_id=2').json()] == [second]
    assert len(client.get('/api/v1/seller/negotiations?seller_id=2&state=qa').json()) == 2
    assert client.get('/api/v1/seller/negotiations').status_code == 422
    client.post(f'/api/v1/negotiations/{first}/messages', json={'content': 'Hello'})
    history = client.get(f'/api/v1/negotiations/{first}/messages?limit=1&offset=1').json()
    assert len(history) == 1 and history[0]['author'] == 'agent_mock'
    assert history[0]['created_at'].endswith('Z')
    assert client.get(f'/api/v1/negotiations/{second}/messages').json() == []
    assert client.post(f'/api/v1/negotiations/{first}/messages', json={'content': '  '}).status_code == 422


def test_replacement_offer_shipping_holds_and_rejection(client):
    nid = start_negotiation(client)
    first = make_offer(client, nid)
    hold = client.post(f'/api/v1/internal/offers/{first}/tools/create_price_hold').json()
    assert hold['expired'] is False
    assert client.post(f'/api/v1/internal/offers/{first}/tools/set_shipping_terms',
                       json={'shipping': 'free'}).json()['shipping'] == 'free'
    second = make_offer(client, nid, 28000)
    assert client.get(f'/api/v1/offers/{first}').json()['status'] == 'superseded'
    assert client.get(f'/api/v1/offers/{first}/holds').json()[0]['expired'] is True
    assert client.post(f'/api/v1/offers/{first}/confirm').status_code == 409
    assert client.post(f'/api/v1/internal/offers/{first}/tools/create_price_hold').status_code == 409
    assert client.post(f'/api/v1/offers/{second}/reject').json()['status'] == 'rejected'
    assert client.get(f'/api/v1/negotiations/{nid}').json()['state'] == 'negotiating'
    assert len(client.get(f'/api/v1/negotiations/{nid}/offers').json()) == 2
    assert client.post(f'/api/v1/offers/{second}/confirm').status_code == 409
    assert make_offer(client, nid, 29000) > second


def test_cancellation_closes_open_work(client):
    nid = start_negotiation(client)
    oid = make_offer(client, nid)
    client.post(f'/api/v1/internal/offers/{oid}/tools/create_price_hold')
    assert client.post(f'/api/v1/negotiations/{nid}/cancel').json()['state'] == 'cancelled'
    assert client.get(f'/api/v1/offers/{oid}').json()['status'] == 'cancelled'
    assert client.get(f'/api/v1/offers/{oid}/holds').json()[0]['expired'] is True
    assert client.post(f'/api/v1/negotiations/{nid}/messages', json={'content': 'Hello'}).status_code == 409
    assert client.post(f'/api/v1/internal/negotiations/{nid}/tools/make_offer',
                       json={'price_cents': 28000}).status_code == 409
    assert client.post(f'/api/v1/offers/{oid}/confirm').status_code == 409


def test_finance_rejection_allows_renegotiation(client):
    nid = start_negotiation(client)
    oid, did = confirmed_deal(client, nid, 60000)
    assert client.post(f'/api/v1/finance/approvals/{did}', json={'approved': False}).json()['status'] == 'rejected'
    assert client.get(f'/api/v1/offers/{oid}').json()['status'] == 'rejected'
    assert client.get(f'/api/v1/negotiations/{nid}').json()['state'] == 'negotiating'
    assert client.get('/api/v1/finance/approvals').json() == []
    assert client.post(f'/api/v1/dev/deals/{did}/pay').status_code == 409
    assert client.post(f'/api/v1/finance/approvals/{did}', json={'approved': True}).status_code == 409
    new_oid, new_did = confirmed_deal(client, nid)
    assert new_oid != oid and new_did != did
    assert client.post(f'/api/v1/dev/deals/{new_did}/pay').json()['status'] == 'completed'


@pytest.mark.parametrize('price,expected', [(50000, 'ready_for_payment'), (50001, 'finance_pending')])
def test_finance_threshold_and_deal_lookup(client, price, expected):
    nid = start_negotiation(client)
    _, did = confirmed_deal(client, nid, price)
    assert client.get(f'/api/v1/deals/{did}').json()['status'] == expected
    assert [d['id'] for d in client.get(f'/api/v1/deals?buyer_id=1&seller_id=2&status={expected}').json()] == [did]
    assert client.get('/api/v1/deals?buyer_id=5').json() == []
    assert client.post(f'/api/v1/negotiations/{nid}/cancel').status_code == 409
    assert client.post(f'/api/v1/internal/negotiations/{nid}/tools/make_offer',
                       json={'price_cents': 27000}).status_code == 409
    assert client.post(f'/api/v1/internal/negotiations/{nid}/tools/escalate_to_seller', json={}).status_code == 409


def test_failed_payment_can_be_retried_without_stock_loss(client, monkeypatch):
    nid = start_negotiation(client)
    _, did = confirmed_deal(client, nid)
    monkeypatch.setattr(ports.payment, 'escrow', lambda *args: 'mock_failed')
    assert client.post(f'/api/v1/dev/deals/{did}/pay').status_code == 409
    assert client.get('/api/v1/listings/1').json()['stock'] == 1
    deal = client.get(f'/api/v1/deals/{did}').json()
    assert deal['status'] == 'ready_for_payment' and deal['payment_status'] == 'not_started'
    monkeypatch.setattr(ports.payment, 'escrow', lambda *args: 'mock_escrowed')
    assert client.post(f'/api/v1/dev/deals/{did}/pay').json()['status'] == 'completed'
    assert client.post(f'/api/v1/dev/deals/{did}/pay').status_code == 409
    assert client.get('/api/v1/listings/1').json()['stock'] == 0


def test_agent_failure_rolls_back_unanswered_message(client, monkeypatch):
    nid = start_negotiation(client)

    def unavailable(*args):
        raise RuntimeError('mock agent unavailable')

    monkeypatch.setattr(ports.agent, 'reply', unavailable)
    assert client.post(f'/api/v1/negotiations/{nid}/messages', json={'content': 'Hello'}).status_code == 502
    assert client.get(f'/api/v1/negotiations/{nid}/messages').json() == []


def test_escalation_closes_offers_and_seller_can_find_it(client):
    nid = start_negotiation(client)
    oid = make_offer(client, nid)
    response = client.post(f'/api/v1/internal/negotiations/{nid}/tools/escalate_to_seller',
                           json={'issue': 'Ask about condition'})
    assert response.json()['state'] == 'escalated'
    assert client.get(f'/api/v1/offers/{oid}').json()['status'] == 'cancelled'
    assert [n['id'] for n in client.get('/api/v1/seller/negotiations?seller_id=2&state=escalated').json()] == [nid]
    assert client.post(f'/api/v1/offers/{oid}/confirm').status_code == 409


@pytest.mark.parametrize('payload', [
    {'price_cents': 0}, {'price_cents': 27000, 'listing_ids': []},
    {'price_cents': 27000, 'listing_ids': [-1]},
])
def test_invalid_offer_input(client, payload):
    nid = start_negotiation(client)
    assert client.post(f'/api/v1/internal/negotiations/{nid}/tools/make_offer', json=payload).status_code == 422
    assert client.get(f'/api/v1/negotiations/{nid}/offers').json() == []


def test_missing_records_return_404(client):
    for path in ('/listings/999', '/negotiations/999', '/negotiations/999/messages',
                 '/negotiations/999/offers', '/offers/999', '/offers/999/holds', '/deals/999'):
        assert client.get('/api/v1' + path).status_code == 404
