"""Deterministic pricing, version, reservation and capability policy."""
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import delete, select

from ..models import BuyerBudget, Hold, InventoryReservation, Listing, Negotiation, Offer, PauseScope, SellerRule, Settings, User, now
from ..security.authentication import utc

OFFER_COOLDOWN_SECONDS = 5


def deny():
    raise HTTPException(409, 'Action not permitted by policy')


def require(condition):
    if not condition:
        deny()


def require_recent_seller(db):
    actor=db.info.get('actor',{})
    if actor.get('kind')=='human':
        from datetime import datetime
        stamp=actor.get('step_up_at')
        if actor.get('role')!='seller' or not stamp or utc(datetime.fromisoformat(stamp))+timedelta(minutes=5)<=now():
            raise HTTPException(403,'Fresh seller MFA required')


def effective_minimum(listing, rules):
    return max(rules.reserve_cents, (listing.price_cents * (100-rules.max_discount_percent)+99)//100)


def paused(db, negotiation):
    settings=db.get(Settings,1)
    return settings.agent_paused or any(
        scope is not None and scope.paused
        for scope in (db.get(PauseScope,f'seller:{negotiation.seller_id}'),
                      db.get(PauseScope,f'negotiation:{negotiation.id}')))


def budget(db, negotiation):
    value=db.get(BuyerBudget,(negotiation.buyer_id,negotiation.listing_id))
    if value is None:
        value=BuyerBudget(buyer_id=negotiation.buyer_id,listing_id=negotiation.listing_id,verdicts=0)
        db.add(value)
        db.flush()
    return value


def release_holds(db, oid, reason='cancelled'):
    for hold in db.scalars(select(Hold).where(Hold.offer_id==oid,Hold.status=='active')):
        hold.status=reason
        hold.expires_at=min(utc(hold.expires_at),now())
        db.execute(delete(InventoryReservation).where(InventoryReservation.hold_id==hold.id))


def cleanup_holds(db):
    from .audit import record
    for hold in db.scalars(select(Hold).where(Hold.status=='active',Hold.expires_at<=now())):
        hold.status='expired'
        offer=db.get(Offer,hold.offer_id)
        negotiation=db.get(Negotiation,offer.negotiation_id)
        db.get(User,negotiation.buyer_id).hold_strikes+=1
        db.execute(delete(InventoryReservation).where(InventoryReservation.hold_id==hold.id))
        record(db,'hold_expired',hold_id=hold.id,offer_id=offer.id)


def listing_terms(db, negotiation, ids):
    require(bool(ids) and len(ids)==len(set(ids)) and negotiation.listing_id in ids and len(ids)<=10)
    listings=[]
    rules=[]
    for lid in sorted(ids):
        listing=db.get(Listing,lid)
        rule=db.get(SellerRule,lid)
        require(listing is not None and rule is not None)
        require(listing.seller_id==negotiation.seller_id and listing.stock>0 and listing.status=='active')
        listings.append(listing)
        rules.append(rule)
    return listings,rules


def check_price(listings,rules,price,*,ladder=False):
    total=sum(item.price_cents for item in listings)
    require(sum(effective_minimum(item,rule) for item,rule in zip(listings,rules))<=price<=total)
    if ladder:
        require(price in {(total*percent+99)//100 for percent in (100,95,90,85,80)})


def check_offer(db, offer):
    cleanup_holds(db)
    negotiation=db.get(Negotiation,offer.negotiation_id)
    listings,rules=listing_terms(db,negotiation,offer.listing_ids)
    require(offer.listing_versions=={str(item.id):item.version for item in listings})
    require(offer.rule_versions=={str(item.listing_id):item.version for item in rules})
    check_price(listings,rules,offer.price_cents)
    require(offer.shipping!='free' or all(rule.free_shipping for rule in rules))
    for listing in listings:
        reservation=db.get(InventoryReservation,listing.id)
        require(reservation is None or db.get(Hold,reservation.hold_id).offer_id==offer.id)
    return negotiation,listings,rules


def public_terms(offer,negotiation,listings):
    return {'offer_id':offer.id,'buyer_id':negotiation.buyer_id,'seller_id':negotiation.seller_id,
            'price_cents':offer.price_cents,'shipping':offer.shipping,
            'listing_ids':offer.listing_ids,'listing_versions':offer.listing_versions,
            'rule_versions':offer.rule_versions,
            'items':[{'id':item.id,'title':item.title,'list_price_cents':item.price_cents} for item in listings]}


if __name__ == '__main__':
    import argparse
    from ..database import Session
    from .audit import lock_market
    parser=argparse.ArgumentParser(description='Run local marketplace maintenance.')
    parser.add_argument('action',choices=['expire-holds'])
    parser.parse_args()
    with Session() as db:
        lock_market(db)
        cleanup_holds(db)
        db.commit()
    print('Expired holds released; unpaid-hold counters updated.')
