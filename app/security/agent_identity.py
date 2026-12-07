"""Separate harness/MCP identities and backend-signed negotiation capabilities."""
from dataclasses import dataclass
from datetime import timedelta, datetime, timezone
import json
import os
import secrets

from fastapi import Depends, Header, HTTPException, Request
import jwt

from ..database import PROJECT_ROOT, db_session
from ..models import AgentRun, Negotiation, Offer, now
from .authentication import COOKIE, digest, utc

TOOLS_BY_STATE = {
    'qa': ('escalate_to_seller', 'update_listing'),
    'negotiating': ('make_offer', 'create_bundle', 'escalate_to_seller', 'update_listing'),
    'offer_open': ('make_offer', 'create_bundle', 'set_shipping_terms', 'create_price_hold', 'escalate_to_seller'),
    'closing': ('accept_deal', 'escalate_to_seller'),
    'escalated': ('escalate_to_seller',),
}


def service_secrets():
    path = PROJECT_ROOT / '.local/agent-secrets.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open('x', encoding='utf-8') as handle:
            json.dump({**{name: secrets.token_urlsafe(48) for name in ('harness_key','mcp_key','signing_key','confirmation_key')},
                       'created_at': now().isoformat()}, handle, indent=2)
    except FileExistsError:
        pass
    values = json.loads(path.read_text(encoding='utf-8'))
    if now() >= datetime.fromisoformat(values['created_at']) + timedelta(days=30):
        raise HTTPException(503, 'Service key rotation required')
    return values


def check_service(request, supplied, name):
    if request.cookies.get(COOKIE):
        raise HTTPException(403, 'Human sessions cannot invoke agent services')
    expected = service_secrets()[name]
    if not supplied or not secrets.compare_digest(supplied, expected):
        raise HTTPException(401, 'Invalid service credential')


def harness_only(request: Request, x_harness_key: str | None = Header(default=None)):
    check_service(request, x_harness_key, 'harness_key')


@dataclass
class AgentContext:
    run_id: str
    negotiation_id: int
    request: Request


def sign_run(run, negotiation):
    claims = {'iss':'digital-bazaar', 'aud':'bazaar-tools', 'sub':'negotiation-agent', 'jti':run.id,
              'iat':int(now().timestamp()), 'exp':int(utc(run.expires_at).timestamp()),
              'buyer_id':negotiation.buyer_id, 'seller_id':negotiation.seller_id,
              'listing_id':negotiation.listing_id, 'negotiation_id':negotiation.id,
              'tools':run.allowed_tools}
    token = jwt.encode(claims, service_secrets()['signing_key'], algorithm='HS256')
    run.credential_hash = digest(token)
    return token


def agent_only(request: Request, authorization: str | None = Header(default=None),
               x_mcp_key: str | None = Header(default=None), db=Depends(db_session)):
    check_service(request, x_mcp_key, 'mcp_key')
    if not authorization or not authorization.startswith('Bearer '):
        raise HTTPException(401, 'Negotiation credential required')
    token = authorization[7:]
    def require(condition):
        if not condition:
            raise ValueError('Invalid capability')
    try:
        claims = jwt.decode(token, service_secrets()['signing_key'], algorithms=['HS256'],
                            audience='bazaar-tools', issuer='digital-bazaar',
                            options={'require':['exp','iat','jti','sub','buyer_id','seller_id','listing_id','negotiation_id','tools']})
        require(claims['sub'] == 'negotiation-agent')
        require(type(claims['jti']) is str)
        require(all(type(claims[field]) is int for field in ('buyer_id','seller_id','listing_id','negotiation_id')))
        run = db.get(AgentRun, claims['jti'])
        require(run and run.credential_hash == digest(token))
        negotiation = db.get(Negotiation, run.negotiation_id)
        require(negotiation and claims['tools'] == run.allowed_tools)
        require(all(claims[field] == getattr(negotiation, field if field != 'negotiation_id' else 'id')
                    for field in ('buyer_id','seller_id','listing_id','negotiation_id')))
        request.state.audit_actor={'kind':'agent','run_id':run.id,'negotiation_id':negotiation.id}
        target = request.path_params.get('nid')
        if 'oid' in request.path_params:
            offer = db.get(Offer, int(request.path_params['oid']))
            require(offer)
            target = offer.negotiation_id
        if target is None or int(target) != negotiation.id:
            request.state.tool_denial_reason = 'scope_mismatch'
            raise ValueError('Invalid capability')
    except (jwt.PyJWTError, ValueError, TypeError, KeyError):
        raise HTTPException(403, 'Invalid negotiation scope or credential') from None
    db.info['actor'] = {'kind':'agent', 'run_id':run.id, 'negotiation_id':negotiation.id}
    return AgentContext(run.id, negotiation.id, request)


def confirmation_token(offer_id, buyer_id, terms_hash, expires):
    return jwt.encode({'iss':'digital-bazaar','aud':'accept-deal','sub':'buyer-confirmation',
                       'offer_id':offer_id,'buyer_id':buyer_id,'terms_hash':terms_hash,
                       'exp':int(expires.timestamp()),'jti':secrets.token_hex(16)},
                      service_secrets()['confirmation_key'], algorithm='HS256')


def validate_confirmation(token, offer_id, buyer_id, terms_hash):
    try:
        claims = jwt.decode(token or '', service_secrets()['confirmation_key'], algorithms=['HS256'],
                            audience='accept-deal', issuer='digital-bazaar', options={'require':['exp','jti','sub']})
        if not (claims['sub']=='buyer-confirmation' and claims['offer_id']==offer_id
                and claims['buyer_id']==buyer_id and claims['terms_hash']==terms_hash):
            raise ValueError('Invalid confirmation')
    except (jwt.PyJWTError, ValueError, TypeError, KeyError):
        raise HTTPException(409, 'Buyer must reconfirm the stored offer terms') from None


if __name__ == '__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['initialize','rotate'])
    action=parser.parse_args().action
    if action=='rotate':
        path=PROJECT_ROOT/'.local/agent-secrets.json'
        replacement={**{name:secrets.token_urlsafe(48) for name in ('harness_key','mcp_key','signing_key','confirmation_key')}, 'created_at':now().isoformat()}
        temp=path.with_suffix('.tmp')
        temp.write_text(json.dumps(replacement,indent=2),encoding='utf-8')
        os.replace(temp,path)
    else:
        service_secrets()
    print('Backend service secrets ready in ignored .local/agent-secrets.json; distribute only each service\'s own key.')
