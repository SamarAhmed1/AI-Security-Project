"""Check the running local stack with a real buyer session and model/tool call.

Creates one demo negotiation and consumes an offer verdict. Uses the generated
buyer2 password locally without printing credentials or service keys.
"""
import argparse
import json
from pathlib import Path
import time
import uuid

import httpx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--listing-id', type=int, default=1)
    parser.add_argument('--complete-purchase', action='store_true', help='Confirm the offer and consume one unit of demo stock.')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    passwords = json.loads((root / '.local/demo-accounts.json').read_text())
    with httpx.Client(base_url='http://127.0.0.1:5173', timeout=15, trust_env=False) as client:
        def command(path, body=None):
            response = client.post('/api/v1' + path, json=body,
                                   headers={'Idempotency-Key': str(uuid.uuid4())})
            response.raise_for_status()
            return response.json()

        page = client.get('/')
        page.raise_for_status()
        assert 'Digital Bazaar' in page.text
        client.get('/health').raise_for_status()
        session = command('/auth/login', {'username': 'buyer2', 'password': passwords['buyer2']})
        client.headers['X-CSRF-Token'] = session['csrf_token']
        listing_response = client.get(f'/api/v1/listings/{args.listing_id}')
        listing_response.raise_for_status()
        listing = listing_response.json()
        price = listing['price_cents']
        negotiation = command('/negotiations', {'listing_id': args.listing_id})
        nid = negotiation['id']
        print(f'Created demo negotiation {nid}.', flush=True)
        command(f'/negotiations/{nid}/begin')
        message = command(f'/negotiations/{nid}/messages', {'content': f'Please offer this item at its listed price of ${price // 100}.{price % 100:02d}.'})
        deadline = time.monotonic() + 100
        while time.monotonic() < deadline:
            response = client.get(f'/api/v1/negotiations/{nid}/messages', params={'order': 'asc'})
            response.raise_for_status()
            replies = [row for row in response.json() if row['id'] > message['id'] and row['author'] == 'agent']
            if replies:
                offers = client.get(f'/api/v1/negotiations/{nid}/offers')
                offers.raise_for_status()
                approved = [row for row in offers.json() if row['status'] == 'open']
                print('Agent reply:', replies[-1]['content'])
                if not approved:
                    raise RuntimeError('Agent replied, but no approved offer was created; inspect service logs/audit.')
                print('Approved offer:', approved[-1]['price_cents'], 'cents')
                print('PASS: frontend proxy, login, queue, real model, MCP tool, and persisted reply/offer.')
                if args.complete_purchase:
                    offer_id = approved[-1]['id']
                    command(f'/offers/{offer_id}/confirm')
                    for _ in range(30):
                        deals = client.get('/api/v1/deals')
                        deals.raise_for_status()
                        deal = next((row for row in deals.json() if row['offer_id'] == offer_id), None)
                        if deal and deal['status'] == 'finance_pending':
                            raise RuntimeError('Purchase needs finance approval; use a demo item under the finance threshold.')
                        if deal and deal['status'] == 'completed':
                            print('PASS: buyer confirmation, automatic acceptance, simulated escrow and shipment.')
                            return
                        time.sleep(1)
                    raise TimeoutError('Confirmed offer was not completed; inspect the closing run.')
                return
            time.sleep(2)
        raise TimeoutError(f'No agent reply for negotiation {nid}; inspect .local/stack logs.')


if __name__ == '__main__':
    main()
