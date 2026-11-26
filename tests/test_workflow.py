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
