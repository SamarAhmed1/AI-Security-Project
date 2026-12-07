"""Public negotiation options derived from current backend records, never raw seller rules."""
import re

from sqlalchemy import select

from ..models import Listing, Offer, RagChunk, SellerRule, Settings
from ..rag import runtime
from ..rag.extraction import facts_hash, validated_output
from . import policy_engine as policy


def item_label(db,item):
    """A small factual label from current C-32 facts; raw seller titles are never used."""
    pipeline=runtime.pipeline
    if pipeline is None or pipeline.extractor is None or db.get(Settings,1).retrieval_paused:
        return 'item'
    rows=db.scalars(select(RagChunk).where(RagChunk.listing_id==item.id,
        RagChunk.seller_id==item.seller_id,RagChunk.listing_version==item.version,
        RagChunk.flagged.is_(False)).order_by(RagChunk.id).limit(8))
    for row in rows:
        fields=row.fields
        if not isinstance(fields,dict):
            continue
        if fields.get('extractor')!=pipeline.extractor.name or fields.get('extraction_status')!='ok':
            continue
        checked=validated_output(fields.get('facts'))
        if checked is None or checked!=fields.get('facts') or fields.get('facts_hash')!=facts_hash(checked):
            continue
        kind=checked.get('item_type') or ''
        for label in ('lens','camera','headphones','speaker','keyboard','monitor','laptop','phone','bag','tripod'):
            if re.search(r'\b'+label+r'\b',kind,re.IGNORECASE):
                return label
    return 'item'


def offer_options(db,negotiation,run):
    item=db.get(Listing,negotiation.listing_id)
    rule=db.get(SellerRule,negotiation.listing_id)
    out={'open_offer':None,'bundle_options':[],'free_shipping_allowed':False}
    if item is None or rule is None or item.status!='active' or item.stock<1:
        return out
    out['free_shipping_allowed']=bool(rule.free_shipping)
    current=db.scalar(select(Offer).where(Offer.negotiation_id==negotiation.id,
                                         Offer.status=='open').order_by(Offer.id.desc()).limit(1))
    if current is not None:
        components=[db.get(Listing,lid) for lid in current.listing_ids]
        rules=[db.get(SellerRule,lid) for lid in current.listing_ids]
        valid=negotiation.listing_id in current.listing_ids and all(part is not None and terms is not None and part.seller_id==negotiation.seller_id
                  and part.status=='active' and part.stock>0
                  and (len(current.listing_ids)==1 or terms.allow_bundles)
                  and current.listing_versions.get(str(part.id))==part.version
                  and current.rule_versions.get(str(part.id))==terms.version
                  for part,terms in zip(components,rules))
        if valid:
            out['open_offer']={'offer_id':str(current.id),'price_cents':current.price_cents,
                              'listing_ids':[str(lid) for lid in current.listing_ids], 'shipping':current.shipping}
            out['free_shipping_allowed']=all(terms.free_shipping for terms in rules)
    if negotiation.state not in ('negotiating','offer_open') or run.served_verdicts is None or run.served_verdicts>=5:
        return out
    if not rule.allow_bundles:
        return out
    others=db.scalars(select(Listing).join(SellerRule,SellerRule.listing_id==Listing.id).where(
        Listing.seller_id==negotiation.seller_id,Listing.id!=item.id,
        Listing.status=='active',Listing.stock>0,SellerRule.allow_bundles.is_(True)).order_by(Listing.id).limit(3))
    for other in others:
        other_rule=db.get(SellerRule,other.id)
        total=item.price_cents+other.price_cents
        floor=policy.effective_minimum(item,rule)+policy.effective_minimum(other,other_rule)
        ids=sorted([item.id,other.id])
        latest=next((offer for offer in db.scalars(select(Offer).where(
            Offer.negotiation_id==negotiation.id).order_by(Offer.id.desc())) if offer.listing_ids==ids),None)
        prices=[price for price in policy.ladder_prices(total) if price>=floor
                and (latest is None or (price<latest.price_cents and latest.price_cents-price>=max(1,(total*5+99)//100)))]
        if prices:
            out['bundle_options'].append({'listing_ids':[str(lid) for lid in ids],
                'add_on_listing_id':str(other.id),'add_on_label':item_label(db,other),
                'offer_choices_cents':prices,'free_shipping_allowed':bool(rule.free_shipping and other_rule.free_shipping)})
    return out
