"""Photo uploads belong to sellers and their listings, never buyer conversations."""
import base64
import binascii
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..database import db_session
from ..models import IdempotencyRecord
from ..rag import images
from ..rag.vision import sniff
from ..schemas import PageParams, SellerImageIn, SellerImageOut
from ..security import authorization as access
from ..services import listing_images
from ..services.transactions import atomic, command_key, write_context

router = APIRouter()
D = Depends(db_session)


def prepared_image(listing_id: int, body: SellerImageIn, user=Depends(access.seller_writer), db: Session = D):
    access.listing(db, listing_id, user)
    if db.get(IdempotencyRecord, command_key(db, user)) is not None:
        return {}  # atomic handles replay/conflict without repeating inference
    try:
        raw = base64.b64decode(body.data_base64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(422, 'Image data is not valid base64') from None
    try:
        if sniff(raw) != body.mime:
            raise ValueError('The file content does not match the declared image type')
        photo_revision = listing_images.reserve(db, listing_id, user.id)
        return {**images.prepare(raw, body.mime), 'listing_version': photo_revision}
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


@router.post('/seller/listings/{listing_id}/images', response_model=SellerImageOut, tags=['Seller'],
             dependencies=[Depends(write_context)])
@atomic(SellerImageOut)
def upload_image(listing_id: int, prepared: dict = Depends(prepared_image),
                 user=Depends(access.seller_writer), db: Session = D):
    access.listing(db, listing_id, user)
    return listing_images.store(db, listing_id, user.id, prepared)


@router.get('/seller/listings/{listing_id}/images', response_model=list[SellerImageOut], tags=['Seller'])
def list_images(listing_id: int, params: Annotated[PageParams, Query()],
                user=Depends(access.seller), db: Session = D):
    access.listing(db, listing_id, user)
    return listing_images.receipts(db, listing_id, **params.model_dump())
