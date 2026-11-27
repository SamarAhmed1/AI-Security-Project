"""Role and ownership checks for human-facing resources."""
from fastapi import HTTPException

from ..models import Deal, Listing, Negotiation, Offer
from ..services.workflow import require
from .authentication import roles

buyer = roles('buyer')
seller = roles('seller')
admin = roles('admin')
finance = roles('finance')
participant = roles('buyer', 'seller')
deal_reader = roles('buyer', 'seller', 'finance')


def same_id(supplied, actual):
    if supplied is not None and supplied != actual:
        raise HTTPException(403, 'Identity must match the signed-in account')


def listing(db, lid, user):
    obj = require(db, Listing, lid)
    if obj.seller_id != user.id:
        raise HTTPException(404, 'Listing not found')
    return obj


def negotiation(db, nid, user):
    obj = require(db, Negotiation, nid)
    owner = obj.buyer_id if user.role == 'buyer' else obj.seller_id
    if user.role not in ('buyer', 'seller') or owner != user.id:
        raise HTTPException(404, 'Negotiation not found')
    return obj


def offer(db, oid, user):
    obj = require(db, Offer, oid)
    negotiation(db, obj.negotiation_id, user)
    return obj


def deal(db, did, user):
    obj = require(db, Deal, did)
    if user.role != 'finance':
        offer(db, obj.offer_id, user)
    return obj


def scope(params, user):
    values = params.model_dump()
    field = 'buyer_id' if user.role == 'buyer' else 'seller_id'
    same_id(values.get(field), user.id)
    values[field] = user.id
    return values
