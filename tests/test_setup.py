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
