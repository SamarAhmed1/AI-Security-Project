from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
class ListingIn(BaseModel):
    seller_id:int
    title:str=Field(min_length=1,max_length=150)
    description:str
    price_cents:int=Field(gt=0)
    stock:int=Field(ge=0,default=1)
class RulesIn(BaseModel):
    reserve_cents:int=Field(ge=0)
    max_discount_percent:int=Field(ge=0,le=100)
    free_shipping:bool=False
class NegotiationIn(BaseModel):
    buyer_id:int
    listing_id:int
class MessageIn(BaseModel):
    content:str=Field(min_length=1, examples=['Would you accept $270?'])
class OfferIn(BaseModel):
    price_cents:int=Field(gt=0)
    listing_ids:list[int]|None=None
class ShippingIn(BaseModel):
    shipping:Literal['standard','free']
class EscalationIn(BaseModel):
    issue:str='manual_review'
class ApprovalIn(BaseModel):
    approved:bool
class PauseIn(BaseModel):
    paused:bool
class ListingPatch(BaseModel):
    title:str|None=Field(default=None,min_length=1,max_length=150)
    description:str|None=None
    price_cents:int|None=Field(default=None,gt=0)
    stock:int|None=Field(default=None,ge=0)


class RecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

class UserOut(RecordOut):
    id: int
    name: str
    role: str

class ListingOut(RecordOut):
    id: int
    seller_id: int
    title: str
    description: str
    price_cents: int
    stock: int
    version: int
    status: str

class RulesOut(RulesIn, RecordOut):
    listing_id: int
    version: int

class NegotiationOut(RecordOut):
    id: int
    buyer_id: int
    seller_id: int
    listing_id: int
    state: str

class MessageOut(RecordOut):
    id: int
    negotiation_id: int
    author: str
    content: str

class OfferOut(RecordOut):
    id: int
    negotiation_id: int
    listing_ids: list[int]
    price_cents: int
    shipping: str
    status: str
    listing_versions: dict[str, int]

class HoldOut(RecordOut):
    id: int
    offer_id: int
    expires_at: datetime

class DealOut(RecordOut):
    id: int
    offer_id: int
    price_cents: int
    status: str
    payment_status: str

class EventOut(RecordOut):
    id: int
    kind: str
    details: dict
    created_at: datetime

class SettingsOut(RecordOut):
    id: int
    agent_paused: bool
