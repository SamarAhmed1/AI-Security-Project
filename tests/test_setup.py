import pytest


def test_health_and_swagger_contract(client):
    assert client.get('/health').json() == {
        'status': 'ok',
        'mode': 'insecure-local-development',
    }
    assert client.get('/docs').status_code == 200
    schema = client.get('/openapi.json').json()
    response = schema['paths']['/api/v1/negotiations/{nid}/messages']['post'][
        'responses'
    ]['200']['content']['application/json']['schema']
    assert response['$ref'] == '#/components/schemas/MessageOut'
    assert schema['components']['schemas']['MessageOut']['properties']['content'][
        'type'
    ] == 'string'


def test_seeded_listings(client):
    listings = client.get('/api/v1/listings').json()
    assert [(item['id'], item['title'], item['stock']) for item in listings] == [
        (1, 'Vintage Camera', 1),
        (2, 'Lens', 1),
    ]


def test_create_listing_after_explicit_seed_ids(client):
    response = client.post('/api/v1/seller/listings', json={
        'seller_id': 2, 'title': 'Tripod', 'description': 'Synthetic tripod',
        'price_cents': 5000, 'stock': 2,
    })
    assert response.status_code == 201
    assert response.json()['id'] > 2
    assert client.get('/api/v1/listings/1').json()['title'] == 'Vintage Camera'



def test_listing_lifecycle_and_search(client):
    assert len(client.get('/api/v1/seller/listings?seller_id=2').json()) == 2
    assert client.get('/api/v1/seller/listings?seller_id=5').status_code == 403
    assert client.get('/api/v1/listings?q=CAMERA').json()[0]['id'] == 1
    assert client.get('/api/v1/listings?q=%').json() == []
    assert [item['id'] for item in client.get('/api/v1/listings?limit=1&offset=1').json()] == [2]

    archived = client.patch('/api/v1/seller/listings/1', json={'status': 'archived'})
    assert archived.status_code == 200
    assert archived.json()['version'] == 2
    assert [item['id'] for item in client.get('/api/v1/listings?status=active').json()] == [2]
    assert client.post('/api/v1/negotiations', json={'buyer_id': 1, 'listing_id': 1}).status_code == 409
    assert client.patch('/api/v1/seller/listings/1', json={'stock': 2}).json()['status'] == 'archived'
    assert client.patch('/api/v1/seller/listings/1', json={'status': 'active'}).json()['status'] == 'active'
    assert client.patch('/api/v1/seller/listings/1', json={'stock': 0}).json()['status'] == 'sold'
    created = client.post('/api/v1/seller/listings', json={
        'seller_id': 2, 'title': 'Tripod', 'description': 'Demo', 'price_cents': 5000, 'stock': 0,
    })
    assert created.json()['status'] == 'sold'


def test_rule_versions_and_event_filter(client):
    first = client.get('/api/v1/seller/listings/1/rules').json()
    edited = client.put('/api/v1/seller/listings/1/rules', json={
        'reserve_cents': 25000, 'max_discount_percent': 10, 'free_shipping': True,
    }).json()
    assert edited['version'] == first['version'] + 1
    assert edited['reserve_cents'] == 25000
    events = client.get('/api/v1/admin/events?kind=rules_changed').json()
    assert len(events) == 1
    assert events[0]['details']['listing_id'] == 1


@pytest.mark.parametrize('body', [{}, {'title': None}, {'title': '   '}, {'stock': -1}, {'unknown': 3}])
def test_invalid_listing_edits_do_not_change_record(client, body):
    before = client.get('/api/v1/listings/1').json()
    assert client.patch('/api/v1/seller/listings/1', json=body).status_code == 422
    assert client.get('/api/v1/listings/1').json() == before


@pytest.mark.parametrize('query', ['limit=0', 'limit=101', 'offset=-1', 'status=invalid', 'seller_id=-1'])
def test_invalid_listing_filters(client, query):
    assert client.get('/api/v1/listings?' + query).status_code == 422
