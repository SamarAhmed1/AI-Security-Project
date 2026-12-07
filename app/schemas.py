"""HTTP contracts shared by the API and its future clients."""
from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import (
    BaseModel, ConfigDict, Field, PositiveInt, StringConstraints,
    computed_field, field_validator, model_validator,
)

ListingStatus = Literal['active', 'sold', 'archived']
NegotiationState = Literal[
    'qa', 'negotiating', 'offer_open', 'closing', 'finance_pending',
    'payment_pending', 'completed', 'escalated', 'cancelled',
]
OfferStatus = Literal['open', 'confirmed', 'accepted', 'rejected', 'superseded', 'cancelled']
DealStatus = Literal['finance_pending', 'ready_for_acceptance', 'ready_for_payment', 'awaiting_delivery', 'completed', 'rejected', 'refunded']
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
MessageText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class InputModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class EmptyToolIn(InputModel):
    """Tools with path-only arguments accept no body fields."""


class PageParams(InputModel):
    limit: int = Field(default=100, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class MessageQuery(PageParams):
    order: Literal['asc', 'desc'] = 'asc'


class ListingQuery(PageParams):
    seller_id: PositiveInt | None = None
    status: ListingStatus | None = None
    q: Title | None = None


class SellerListingsQuery(ListingQuery):
    seller_id: PositiveInt


class NegotiationQuery(PageParams):
    buyer_id: PositiveInt | None = None
    seller_id: PositiveInt | None = None
    listing_id: PositiveInt | None = None
    state: NegotiationState | None = None


class SellerNegotiationsQuery(NegotiationQuery):
    seller_id: PositiveInt


class DealQuery(PageParams):
    buyer_id: PositiveInt | None = None
    seller_id: PositiveInt | None = None
    status: DealStatus | None = None


class EventQuery(PageParams):
    alerts: bool = False
    kind: str | None = Field(default=None, min_length=1, max_length=80)


class ListingIn(InputModel):
    seller_id: PositiveInt | None = None
    title: Title
    description: str = Field(max_length=10000)
    price_cents: int = Field(gt=0)
    stock: int = Field(ge=0, default=1)


class RulesIn(InputModel):
    reserve_cents: int = Field(ge=0)
    max_discount_percent: int = Field(ge=0, le=100)
    free_shipping: bool = False
    allow_bundles: bool = False


class NegotiationIn(InputModel):
    buyer_id: PositiveInt | None = None
    listing_id: PositiveInt


class MessageIn(InputModel):
    content: MessageText = Field(examples=['Would you accept $270?'])


# 5 MB of image bytes as base64 (4 characters per 3 bytes, padded).
MAX_IMAGE_BASE64 = 4 * ((5 * 1024 * 1024 + 2) // 3)


class SellerImageIn(InputModel):
    mime: Literal['image/jpeg', 'image/png', 'image/webp']
    data_base64: str = Field(min_length=8, max_length=MAX_IMAGE_BASE64)


class OfferIn(InputModel):
    price_cents: int = Field(gt=0,le=2147483647,strict=True)
    listing_ids: list[Annotated[int,Field(gt=0,strict=True)]] | None = Field(default=None, min_length=1,max_length=10)


class ShippingIn(InputModel):
    shipping: Literal['standard', 'free']


class EscalationIn(InputModel):
    issue: Literal['manual_review','condition_question','outside_rules','suspected_abuse'] = 'manual_review'


class ApprovalIn(InputModel):
    approved: bool


class PauseIn(InputModel):
    paused: bool
    scope: Literal['global','seller','negotiation','retrieval'] = 'global'
    target_id: PositiveInt | None = None

    @model_validator(mode='after')
    def validate_target(self):
        if (self.scope in ('seller','negotiation')) != (self.target_id is not None):
            raise ValueError('A target ID is required only for seller/negotiation scope.')
        return self


class ListingPatch(InputModel):
    title: Title | None = None
    description: str | None = Field(default=None, max_length=10000)
    faq: str | None = Field(default=None, max_length=2000)
    price_cents: int | None = Field(default=None, gt=0)
    stock: int | None = Field(default=None, ge=0)
    status: Literal['active', 'archived'] | None = None

    @model_validator(mode='after')
    def require_changes(self):
        if not self.model_fields_set:
            raise ValueError('Provide at least one field to update.')
        if any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError('Updated fields cannot be null.')
        return self


class RecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    @field_validator('created_at', 'expires_at', check_fields=False)
    @classmethod
    def normalize_utc(cls, value):
        # SQLite returns timezone-naive datetimes; all stored dates are UTC.
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class CreatedOut(RecordOut):
    created_at: datetime


class UserOut(RecordOut):
    id: int
    name: str
    role: str


class ListingOut(CreatedOut):
    id: int
    seller_id: int
    title: str
    description: str
    price_cents: int
    stock: int
    version: int
    photo_revision: int | None = None
    status: ListingStatus
    faq: str


class RulesOut(RulesIn, RecordOut):
    listing_id: int
    version: int


class NegotiationOut(CreatedOut):
    id: int
    buyer_id: int
    seller_id: int
    listing_id: int
    state: NegotiationState
    seller_taken_over: bool


class MessageOut(CreatedOut):
    id: int
    negotiation_id: int
    author: str
    content: str


class SellerImageOut(CreatedOut):
    """Upload receipt. Never includes the image, its description or its facts."""
    id: int
    listing_id: int
    listing_version: int
    mime: str
    size_bytes: int
    sha256: str
    status: Literal['ok', 'quarantined']


class OfferOut(CreatedOut):
    id: int
    negotiation_id: int
    listing_ids: list[int]
    price_cents: int
    shipping: Literal['standard', 'free']
    status: OfferStatus
    listing_versions: dict[str, int]
    rule_versions: dict[str, int]


class HoldOut(RecordOut):
    id: int
    offer_id: int
    expires_at: datetime
    status: str

    @computed_field
    @property
    def expired(self) -> bool:
        return self.expires_at <= datetime.now(timezone.utc)


class DealOut(CreatedOut):
    id: int
    offer_id: int
    price_cents: int
    status: DealStatus
    payment_status: str
    terms: dict
    finance_required: bool
    finance_approved_by: int | None


class EventOut(CreatedOut):
    id: int
    kind: str
    details: dict
    previous_hash: str
    entry_hash: str


class SettingsOut(RecordOut):
    id: int
    agent_paused: bool
    retrieval_paused: bool
    scopes: list[dict] = Field(default_factory=list)


class LoginIn(InputModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=256)


class MFAIn(InputModel):
    code: str = Field(pattern=r'^\d{6}$')


class PasswordIn(InputModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


class AuthUserOut(UserOut):
    username: str | None


class SessionOut(BaseModel):
    user: AuthUserOut
    mfa_required: bool
    enrollment_required: bool
    csrf_token: str
    expires_at: datetime
    idle_expires_at: datetime
    step_up_expires_at: datetime | None


class EnrollmentOut(BaseModel):
    secret: str
    provisioning_uri: str


class SecurityNoticeOut(CreatedOut):
    id: int
    message: str
    listing_id: int | None


class ProposalIn(InputModel):
    description: str | None = Field(default=None,max_length=2000)
    faq: str | None = Field(default=None,max_length=2000)

    @model_validator(mode='after')
    def require_proposal(self):
        if not self.model_fields_set or any(getattr(self,key) is None for key in self.model_fields_set):
            raise ValueError('Propose a description or FAQ change.')
        return self


class ProposalOut(CreatedOut):
    id: int
    negotiation_id: int
    listing_id: int
    listing_version: int
    changes: dict
    status: str


class RefundIn(InputModel):
    reason: Literal['cancelled_order','item_not_received','item_not_as_described']


class RefundOut(CreatedOut):
    id: int
    deal_id: int
    reason: str
    status: str
    approved_by: int | None
