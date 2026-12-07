"""Seller-owned listing photos: bounded inference and version-scoped storage."""
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import func, select

from ..models import Listing, SellerImage, now
from .audit import lock_market, record
from .policy_engine import require_recent_seller
from .workflow import ensure, rate_limit, require, save

IMAGES_PER_HOUR = 5
MAX_IMAGES_PER_LISTING = 5


def writable_listing(db, listing_id, seller_id):
    listing = require(db, Listing, listing_id)
    if listing.seller_id != seller_id:
        raise HTTPException(404, 'Listing not found')
    ensure(listing.status != 'archived', 'Archived listings cannot receive photos')
    return listing


def reserve(db, listing_id, seller_id):
    """Charge inference attempts before model work, releasing the market lock."""
    lock_market(db)
    require_recent_seller(db)
    listing = writable_listing(db, listing_id, seller_id)
    count = db.scalar(select(func.count()).select_from(SellerImage).where(
        SellerImage.listing_id == listing_id, SellerImage.listing_version == listing.photo_revision))
    ensure(count < MAX_IMAGES_PER_LISTING, 'Image limit reached for this listing')
    recent = db.scalar(select(func.count()).select_from(SellerImage).where(
        SellerImage.seller_id == seller_id, SellerImage.created_at > now() - timedelta(hours=1)))
    if recent >= IMAGES_PER_HOUR:
        raise HTTPException(429, 'Request quota exceeded')
    rate_limit(db, f'images:seller:{seller_id}', IMAGES_PER_HOUR, 3600)
    photo_revision = listing.photo_revision
    db.commit()
    return photo_revision


def store(db, listing_id, seller_id, prepared):
    lock_market(db)
    require_recent_seller(db)
    listing = writable_listing(db, listing_id, seller_id)
    ensure(listing.photo_revision == prepared['listing_version'], 'Listing changed during upload; upload again')
    count = db.scalar(select(func.count()).select_from(SellerImage).where(
        SellerImage.listing_id == listing_id, SellerImage.listing_version == listing.photo_revision))
    ensure(count < MAX_IMAGES_PER_LISTING, 'Image limit reached for this listing')
    image = SellerImage(listing_id=listing_id, seller_id=seller_id, **prepared)
    db.add(image)
    db.flush()
    record(db, 'seller_image_uploaded', listing_id=listing_id, version=listing.version, photo_revision=listing.photo_revision,
           image_id=image.id, sha256=image.sha256, mime=image.mime, size_bytes=image.size_bytes,
           status=image.status, flags=image.flags, vision_model=image.vision_model,
           extractor=image.extractor, facts_hash=image.facts_hash,
           dropped_fields=(image.facts or {}).get('dropped_fields'))
    return save(db, image)


def receipts(db, listing_id, limit=100, offset=0):
    return list(db.scalars(select(SellerImage).where(SellerImage.listing_id == listing_id)
                           .order_by(SellerImage.id).limit(limit).offset(offset)))
