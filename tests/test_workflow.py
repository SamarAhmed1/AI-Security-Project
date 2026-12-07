import pytest
from app.integrations import ports

P='/api/v1'


def start_negotiation(c,buyer_id=1,listing_id=1):
    response=c.post(P+'/negotiations',json={'buyer_id':buyer_id,'listing_id':listing_id})
    assert response.status_code==201,response.text
    return response.json()['id']


def make_offer(c,nid,price=27000,ids=None):
    tool='create_bundle' if ids and len(ids)>1 else 'make_offer'
    body={'price_cents':price}
    if ids is not None: body['listing_ids']=ids
    response=c.post(P+f'/internal/negotiations/{nid}/tools/{tool}',json=body)
    assert response.status_code==200,response.text
    return response.json()['id']


def confirm(c,oid):
    response=c.post(P+f'/offers/{oid}/confirm')
    assert response.status_code==200,response.text
    return next(item['id'] for item in c.get(P+'/deals').json() if item['offer_id']==oid)


def accept(c,oid):
    return c.post(P+f'/internal/offers/{oid}/tools/accept_deal')


def test_workflow(client):
    c=client
    nid=start_negotiation(c)
    reply=c.post(P+f'/negotiations/{nid}/messages',json={'content':'Hello'})
    assert reply.json()['author']=='agent_mock'
    history=c.get(P+f'/negotiations/{nid}/messages').json()
    assert [(item['author'],item['content']) for item in history]==[
        ('buyer','Hello'),('agent_mock','Development placeholder: agent is not connected.')]
    oid=make_offer(c,nid)
    assert accept(c,oid).status_code==403
    did=confirm(c,oid)
    result=accept(c,oid)
    assert result.status_code==200,result.text
    assert result.json()['status']=='completed'
    assert c.get(P+f'/deals/{did}').json()['payment_status']=='mock_escrowed'
    assert c.get(P+'/listings/1').json()['stock']==0
    assert c.post(P+f'/dev/deals/{did}/pay').status_code==409


def test_finance(client, bundle_enabled):
    c=client;nid=start_negotiation(c)
    oid=make_offer(c,nid,58500,[1,2]);did=confirm(c,oid)
    assert c.get(P+f'/deals/{did}').json()['status']=='finance_pending'
    assert accept(c,oid).status_code==403
    assert c.post(P+f'/finance/approvals/{did}',json={'approved':True}).json()['status']=='ready_for_acceptance'
    assert accept(c,oid).json()['status']=='completed'
    assert c.get(P+'/listings/2').json()['stock']==0


def test_negotiation_discovery_and_history(client):
    first=start_negotiation(client);second=start_negotiation(client,5,2)
    assert [n['id'] for n in client.get(P+'/negotiations?buyer_id=1').json()]==[first]
    assert [n['id'] for n in client.get(P+'/negotiations?buyer_id=5&listing_id=2').json()]==[second]
    assert len(client.get(P+'/seller/negotiations?seller_id=2&state=qa').json())==2
    assert client.get(P+'/seller/negotiations').status_code==422
    client.post(P+f'/negotiations/{first}/messages',json={'content':'Hello'})
    history=client.get(P+f'/negotiations/{first}/messages?limit=1&offset=1').json()
    assert len(history)==1 and history[0]['author']=='agent_mock'
    assert history[0]['created_at'].endswith('Z')
    newest=client.get(P+f'/negotiations/{first}/messages?order=desc&limit=1').json()
    assert len(newest)==1 and newest[0]['author']=='agent_mock'
    assert client.get(P+f'/negotiations/{first}/messages?order=sideways').status_code==422
    assert client.get(P+f'/negotiations/{second}/messages').json()==[]
    assert client.post(P+f'/negotiations/{first}/messages',json={'content':'  '}).status_code==422


def test_replacement_offer_shipping_holds_and_rejection(client):
    nid=start_negotiation(client);first=make_offer(client,nid)
    assert client.post(P+f'/internal/offers/{first}/tools/create_price_hold').json()['expired'] is False
    assert client.post(P+f'/internal/offers/{first}/tools/set_shipping_terms',json={'shipping':'free'}).json()['shipping']=='free'
    second=make_offer(client,nid,28500)
    assert client.get(P+f'/offers/{first}').json()['status']=='superseded'
    assert client.get(P+f'/offers/{first}/holds').json()[0]['expired'] is True
    assert client.post(P+f'/offers/{first}/confirm').status_code==409
    assert client.post(P+f'/internal/offers/{first}/tools/create_price_hold').status_code==409
    assert client.post(P+f'/offers/{second}/reject').json()['status']=='rejected'
    assert client.get(P+f'/negotiations/{nid}').json()['state']=='negotiating'
    assert len(client.get(P+f'/negotiations/{nid}/offers').json())==2
    assert client.post(P+f'/offers/{second}/confirm').status_code==409
    assert make_offer(client,nid,30000)>second


def test_cancellation_closes_open_work(client):
    nid=start_negotiation(client);oid=make_offer(client,nid)
    client.post(P+f'/internal/offers/{oid}/tools/create_price_hold')
    assert client.post(P+f'/negotiations/{nid}/cancel').json()['state']=='cancelled'
    assert client.get(P+f'/offers/{oid}').json()['status']=='cancelled'
    assert client.get(P+f'/offers/{oid}/holds').json()[0]['expired'] is True
    assert client.post(P+f'/negotiations/{nid}/messages',json={'content':'Hello'}).status_code==409
    assert client.post(P+f'/internal/negotiations/{nid}/tools/make_offer',json={'price_cents':28500}).status_code==403
    assert client.post(P+f'/offers/{oid}/confirm').status_code==409


def test_finance_rejection_allows_renegotiation(client, bundle_enabled):
    nid=start_negotiation(client);oid=make_offer(client,nid,58500,[1,2]);did=confirm(client,oid)
    assert client.post(P+f'/finance/approvals/{did}',json={'approved':False}).json()['status']=='rejected'
    assert client.get(P+f'/offers/{oid}').json()['status']=='rejected'
    assert client.get(P+f'/negotiations/{nid}').json()['state']=='negotiating'
    assert client.get(P+'/finance/approvals').json()==[]
    assert client.post(P+f'/dev/deals/{did}/pay').status_code==409
    assert client.post(P+f'/finance/approvals/{did}',json={'approved':True}).status_code==409
    next_offer=make_offer(client,nid);confirm(client,next_offer)
    assert accept(client,next_offer).json()['status']=='completed'


@pytest.mark.parametrize('price,expected',[(50000,'ready_for_acceptance'),(50001,'finance_pending')])
def test_finance_threshold_and_deal_lookup(client,price,expected):
    listing=client.post(P+'/seller/listings',json={'title':'Threshold item','description':'Synthetic','price_cents':price}).json()['id']
    client.put(P+f'/seller/listings/{listing}/rules',json={'reserve_cents':price,'max_discount_percent':0})
    nid=start_negotiation(client,listing_id=listing);oid=make_offer(client,nid,price);did=confirm(client,oid)
    assert client.get(P+f'/deals/{did}').json()['status']==expected
    assert [d['id'] for d in client.get(P+f'/deals?buyer_id=1&seller_id=2&status={expected}').json()]==[did]
    assert client.get(P+'/deals?buyer_id=5').json()==[]
    # Consent can be withdrawn until execution commits.
    assert client.post(P+f'/negotiations/{nid}/cancel').status_code==200
    assert accept(client,oid).status_code==403


def test_failed_payment_can_be_retried_without_stock_loss(client,monkeypatch):
    nid=start_negotiation(client);oid=make_offer(client,nid);did=confirm(client,oid)
    monkeypatch.setattr(ports.payment,'escrow',lambda *args:'mock_failed')
    assert accept(client,oid).status_code==409
    assert client.get(P+'/listings/1').json()['stock']==1
    deal=client.get(P+f'/deals/{did}').json()
    assert deal['status']=='ready_for_acceptance' and deal['payment_status']=='not_started'
    monkeypatch.setattr(ports.payment,'escrow',lambda *args:'mock_escrowed')
    confirm(client,oid)
    assert accept(client,oid).json()['status']=='completed'
    assert client.post(P+f'/dev/deals/{did}/pay').status_code==409


def test_agent_failure_rolls_back_unanswered_message(client,monkeypatch):
    nid=start_negotiation(client)
    def unavailable(*args): raise RuntimeError('mock agent unavailable')
    monkeypatch.setattr(ports.agent,'reply',unavailable)
    assert client.post(P+f'/negotiations/{nid}/messages',json={'content':'Hello'}).status_code==502
    assert client.get(P+f'/negotiations/{nid}/messages').json()==[]


def test_escalation_closes_offers_and_seller_can_find_it(client):
    nid=start_negotiation(client);oid=make_offer(client,nid)
    response=client.post(P+f'/internal/negotiations/{nid}/tools/escalate_to_seller',json={'issue':'condition_question'})
    assert response.json()['state']=='escalated',response.text
    assert client.get(P+f'/offers/{oid}').json()['status']=='cancelled'
    assert [n['id'] for n in client.get(P+'/seller/negotiations?seller_id=2&state=escalated').json()]==[nid]
    assert client.post(P+f'/offers/{oid}/confirm').status_code==409


@pytest.mark.parametrize('payload',[{'price_cents':0},{'price_cents':27000,'listing_ids':[]},{'price_cents':27000,'listing_ids':[-1]}])
def test_invalid_offer_input(client,payload):
    nid=start_negotiation(client)
    assert client.post(P+f'/internal/negotiations/{nid}/tools/make_offer',json=payload).status_code==422
    assert client.get(P+f'/negotiations/{nid}/offers').json()==[]


def test_missing_records_return_404(client):
    for path in ('/listings/999','/negotiations/999','/negotiations/999/messages','/negotiations/999/offers','/offers/999','/offers/999/holds','/deals/999'):
        assert client.get(P+path).status_code==404
