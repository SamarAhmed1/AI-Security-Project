"""Deterministic pricing, version, reservation and capability policy."""
from datetime import timedelta
import re

from fastapi import HTTPException
from sqlalchemy import delete, select

from ..models import AgentRun, BuyerBudget, Hold, InventoryReservation, Listing, Message, Negotiation, Offer, PauseScope, SellerRule, Settings, User, now
from ..security.authentication import utc

OFFER_COOLDOWN_SECONDS = 5
LADDER_PERCENTS = (100, 95, 90, 85, 80)
# One plain amount in the buyer's own message ("250", "$1,200", "340.50").
# Numbers glued to letters or % ("2nd", "10%", "4k") are not prices.
_AMOUNT = re.compile(r'(?<![\w.$])\$?(\d{1,3}(?:,\d{3})+|\d{1,7})(?:\.(\d{2}))?(?![\w%])')
_PRICE_REQUEST = re.compile(r'\b(?:price|pricing|budget|discount|negotiate|negotiating|bargain|bundle)\b|'
                            r'\b(?:offer|pay|spend|take|accept|do|sell|give)\b.{0,60}\$?\d|'
                            r'\b(?:buy|want|get|have)\b.{0,100}\bfor\s*\$?\d|'
                            r'\b(?:how|what)\s+about\s*\$?\d|\b\d+(?:\.\d{2})?\s+for\b|^\s*\$?\d+(?:\.\d{2})?\s*[?!.,]*\s*$', re.IGNORECASE)
_SELLER_REQUEST = re.compile(r'\b(?:speak|talk|connect|contact)\b.{0,50}\b(?:human|seller)\b|'
                             r'\bask\b.{0,30}\bseller\b.{0,30}\b(?:review|contact|help)\b|'
                             r'\b(?:human|seller)\b.{0,40}\b(?:review|contact)\b', re.IGNORECASE)


def seller_review_request(text):
    return isinstance(text,str) and bool(_SELLER_REQUEST.search(text[:2000]))


def pricing_request(text):
    """Buyer pricing intent; never a discount or checkout authorization."""
    return isinstance(text,str) and bool(_PRICE_REQUEST.search(text[:2000]))


def ordinary_bargaining_request(text):
    return (pricing_request(text) and not seller_review_request(text)
            and (buyer_bid_cents(text) is not None
                 or bool(re.search(r'\b(?:negotiate|negotiating|bargain|discount|bundle)\b',text,re.IGNORECASE))))


def price_only_request(text):
    """Keep bundles, shipping and listing edits on their own existing tool paths."""
    return (ordinary_bargaining_request(text)
            and not re.search(r'\b(?:bundle|both|together|shipping|delivery|hold|faq|description)\b|'
                              r'\b(?:and|with)\s+(?:(?:a|the)\s+)?(?:lens|camera|tripod|bag)\b',text,re.IGNORECASE))


def escalation_permitted(db,run,negotiation):
    message=db.get(Message,run.message_id) if run.message_id else None
    if message is None or message.author!='buyer' or message.negotiation_id!=negotiation.id:
        return True
    return not ordinary_bargaining_request(message.content)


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
    require(len(ids)==1 or all(rule.allow_bundles for rule in rules))
    return listings,rules


def ladder_prices(total):
    return [(total*percent+99)//100 for percent in LADDER_PERCENTS]


def next_counter(listing, rule, verdicts):
    """Stop descending at the last valid rung; the shared five-attempt cap still applies."""
    if verdicts>=5:
        return None
    valid=[price for price in ladder_prices(listing.price_cents) if price>=effective_minimum(listing,rule)]
    return valid[min(max(verdicts,0),len(valid)-1)] if valid else None


def buyer_bid_cents(text):
    """The single price a buyer proposed in their own words, in cents; None if absent or ambiguous.

    Deterministic parsing of the buyer's stored message (never of model output), so
    the model cannot invent a "buyer price" to unlock a non-ladder offer."""
    if not isinstance(text, str):
        return None
    amounts = {int(whole.replace(',', ''))*100+int(cents or 0) for whole, cents in _AMOUNT.findall(text[:2000])}
    amounts.discard(0)
    return amounts.pop() if len(amounts) == 1 else None


def acceptable_bid(listing, rule, verdicts, text, open_offer_cents=None):
    """Buyer's price to offer instead of countering lower, or None.

    Only when it meets the next counter (the agent never concedes more than the policy
    step) and is below any offer already open (otherwise the open offer is the answer)."""
    step = next_counter(listing, rule, verdicts)
    bid = buyer_bid_cents(text)
    if step is None or bid is None or bid < step:
        return None
    if open_offer_cents is not None and bid >= open_offer_cents:
        return None
    return min(bid, listing.price_cents)


def open_offer_price(db, negotiation):
    offer = db.scalar(select(Offer).where(Offer.negotiation_id == negotiation.id, Offer.status == 'open')
                      .order_by(Offer.id.desc()).limit(1))
    return offer.price_cents if offer is not None and offer.listing_ids == [negotiation.listing_id] else None


def run_accepted_bid(db, actor, negotiation):
    """The buyer price an agent run may offer, re-derived from backend records (never the model).

    Uses the stored buyer message that queued the run and the verdict count frozen when
    the run's first context was served (AgentRun.served_verdicts). The context endpoint
    and the tool checks share buyer-price eligibility; other tool checks still apply.
    Current seller rules and open offers are rechecked on every call."""
    run = db.get(AgentRun, actor.get('run_id')) if actor.get('kind') == 'agent' else None
    message = db.get(Message, run.message_id) if run is not None and run.message_id else None
    if (message is None or message.author != 'buyer' or message.negotiation_id != run.negotiation_id
            or run.negotiation_id != negotiation.id or run.served_verdicts is None):
        return None
    listing = db.get(Listing, negotiation.listing_id)
    rule = db.get(SellerRule, negotiation.listing_id)
    if listing is None or rule is None:
        return None
    return acceptable_bid(listing, rule, run.served_verdicts, message.content, open_offer_price(db, negotiation))


def run_offer_choices(db, actor, negotiation):
    """Public choices for a served run; the model chooses the negotiation tactic.

    Keep the frozen concession step, exact parsed-bid exception and 5% rule.
    Calls without served context retain the existing ladder-only restrictions.
    """
    run = db.get(AgentRun, actor.get('run_id')) if actor.get('kind') == 'agent' else None
    if run is None or run.served_verdicts is None:
        return None
    require(run.negotiation_id == negotiation.id)
    if negotiation.state not in ('negotiating', 'offer_open'):
        return {'offer_choices_cents': [], 'open_offer_cents': None}
    listing = db.get(Listing, negotiation.listing_id)
    rule = db.get(SellerRule, negotiation.listing_id)
    if listing is None or rule is None:
        return {'offer_choices_cents': [], 'open_offer_cents': None}
    latest = db.scalar(select(Offer).where(Offer.negotiation_id == negotiation.id)
                       .order_by(Offer.id.desc()).limit(1))
    single = latest if latest is not None and latest.listing_ids == [listing.id] else None
    current = single if (single is not None and single.status == 'open'
                         and single.listing_versions == {str(listing.id): listing.version}
                         and single.rule_versions == {str(listing.id): rule.version}) else None
    message = db.get(Message, run.message_id) if run.message_id else None
    bid = (buyer_bid_cents(message.content) if message is not None and message.author == 'buyer'
           and message.negotiation_id == negotiation.id else None)
    if current is not None and bid is not None and bid >= current.price_cents:
        return {'offer_choices_cents': [], 'open_offer_cents': current.price_cents}
    accepted = run_accepted_bid(db, actor, negotiation)
    step = next_counter(listing, rule, run.served_verdicts)
    choices = set()
    if step is not None:
        minimum = max(step, accepted or 0)
        concession = max(1, (listing.price_cents * 5 + 99) // 100)
        for price in ladder_prices(listing.price_cents):
            if price < minimum:
                continue
            if single is not None and (price >= single.price_cents or single.price_cents - price < concession):
                continue
            choices.add(price)
        if accepted is not None:
            choices.add(accepted)
    return {'offer_choices_cents': sorted(choices, reverse=True),
            'open_offer_cents': current.price_cents if current is not None else None}


def check_price(listings,rules,price,*,ladder=False,buyer_bid=None):
    total=sum(item.price_cents for item in listings)
    require(sum(effective_minimum(item,rule) for item,rule in zip(listings,rules))<=price<=total)
    if ladder:
        # Agents use ladder prices, or exactly the buyer's own price the backend accepted.
        require(price in set(ladder_prices(total)) or (buyer_bid is not None and price==buyer_bid))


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
