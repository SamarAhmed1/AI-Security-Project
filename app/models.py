from datetime import date, datetime, timezone

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, JSON, LargeBinary, String, Text, false, func, text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.dialects.postgresql import JSONB

from .database import Base

def now():
    return datetime.now(timezone.utc)


class CreatedRecord:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now, server_default=func.current_timestamp()
    )


class User(Base):
    __tablename__ = 'users'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(30))
    username: Mapped[str | None] = mapped_column(String(100), unique=True)
    password_hash: Mapped[str | None] = mapped_column(Text)
    totp_secret: Mapped[str | None] = mapped_column(Text)
    totp_last_counter: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, server_default=func.current_timestamp())
    hold_strikes: Mapped[int] = mapped_column(default=0, server_default='0')


class AuthSession(Base):
    __tablename__ = 'auth_sessions'
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    mfa_verified: Mapped[bool] = mapped_column(default=False)
    pending_totp_secret: Mapped[str | None] = mapped_column(Text)
    mfa_failures: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, server_default=func.current_timestamp())
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, server_default=func.current_timestamp())
    rotated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, server_default=func.current_timestamp())
    step_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SecurityNotice(CreatedRecord, Base):
    __tablename__ = 'security_notices'
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    message: Mapped[str] = mapped_column(String(250))
    listing_id: Mapped[int | None] = mapped_column(ForeignKey('listings.id'))


class LoginThrottle(Base):
    __tablename__ = 'login_throttles'
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    failures: Mapped[int] = mapped_column(default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    window_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, server_default=func.current_timestamp())


class Listing(CreatedRecord, Base):
    __tablename__ = 'listings'
    id: Mapped[int] = mapped_column(primary_key=True)
    seller_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    title: Mapped[str] = mapped_column(String(150))
    description: Mapped[str] = mapped_column(Text)
    price_cents: Mapped[int]
    stock: Mapped[int] = mapped_column(default=1)
    version: Mapped[int] = mapped_column(default=1)
    photo_context_version: Mapped[int | None]
    status: Mapped[str] = mapped_column(String(30), default='active')
    faq: Mapped[str] = mapped_column(Text, default='', server_default=text("''"))
    __table_args__ = (CheckConstraint('stock >= 0', name='ck_listings_stock_nonnegative'),)


    @property
    def photo_revision(self) -> int:
        return self.version if self.photo_context_version is None else self.photo_context_version

    def advance_version(self, *, photo_content_changed: bool = True) -> None:
        self.photo_context_version = None if photo_content_changed else self.photo_revision
        self.version += 1


class SellerRule(Base):
    __tablename__ = 'seller_rules'
    listing_id: Mapped[int] = mapped_column(ForeignKey('listings.id'), primary_key=True)
    reserve_cents: Mapped[int]
    max_discount_percent: Mapped[int]
    free_shipping: Mapped[bool] = mapped_column(default=False)
    allow_bundles: Mapped[bool] = mapped_column(default=False, server_default=false())
    version: Mapped[int] = mapped_column(default=1)


class Negotiation(CreatedRecord, Base):
    __tablename__ = 'negotiations'
    id: Mapped[int] = mapped_column(primary_key=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    seller_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    listing_id: Mapped[int] = mapped_column(ForeignKey('listings.id'))
    state: Mapped[str] = mapped_column(String(30), default='qa')
    rejected_tools: Mapped[int] = mapped_column(default=0, server_default='0')
    seller_taken_over: Mapped[bool] = mapped_column(default=False, server_default='false')


class Message(CreatedRecord, Base):
    __tablename__ = 'messages'
    id: Mapped[int] = mapped_column(primary_key=True)
    negotiation_id: Mapped[int] = mapped_column(ForeignKey('negotiations.id'))
    author: Mapped[str] = mapped_column(String(30))
    content: Mapped[str] = mapped_column(Text)


class Offer(CreatedRecord, Base):
    __tablename__ = 'offers'
    id: Mapped[int] = mapped_column(primary_key=True)
    negotiation_id: Mapped[int] = mapped_column(ForeignKey('negotiations.id'))
    listing_ids: Mapped[list[int]] = mapped_column(JSON)
    price_cents: Mapped[int]
    shipping: Mapped[str] = mapped_column(String(30), default='standard')
    status: Mapped[str] = mapped_column(String(30), default='open')
    listing_versions: Mapped[dict[str, int]] = mapped_column(JSON)
    rule_versions: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), 'postgresql'), default=dict, server_default='{}')


class Hold(Base):
    __tablename__ = 'holds'
    id: Mapped[int] = mapped_column(primary_key=True)
    offer_id: Mapped[int] = mapped_column(ForeignKey('offers.id'))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30), default='active', server_default='active')


class Deal(CreatedRecord, Base):
    __tablename__ = 'deals'
    id: Mapped[int] = mapped_column(primary_key=True)
    offer_id: Mapped[int] = mapped_column(ForeignKey('offers.id'), unique=True)
    price_cents: Mapped[int]
    status: Mapped[str] = mapped_column(String(30))
    payment_status: Mapped[str] = mapped_column(String(30), default='not_started')
    terms: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), 'postgresql'), default=dict, server_default='{}')
    terms_hash: Mapped[str] = mapped_column(String(64), default='', server_default=text("''"))
    business_day: Mapped[date | None] = mapped_column(Date)
    finance_required: Mapped[bool] = mapped_column(default=False, server_default='false')
    finance_approved_by: Mapped[int | None] = mapped_column(ForeignKey('users.id', name='fk_deals_finance_approver'))
    finance_approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Event(Base):
    __tablename__ = 'events'
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(80))
    details: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    previous_hash: Mapped[str] = mapped_column(String(64), default='', server_default=text("''"))
    entry_hash: Mapped[str] = mapped_column(String(64), default='', server_default=text("''"))
    payload: Mapped[str] = mapped_column(Text, default='', server_default=text("''"))


class Settings(Base):
    __tablename__ = 'settings'
    id: Mapped[int] = mapped_column(primary_key=True)
    agent_paused: Mapped[bool] = mapped_column(default=False)
    retrieval_paused: Mapped[bool] = mapped_column(default=False, server_default='false')
    audit_head: Mapped[str] = mapped_column(String(64), default='0' * 64, server_default='0' * 64)
    ledger_key: Mapped[str] = mapped_column(String(64), default=lambda: __import__('secrets').token_hex(32), server_default=text("''"))


class AgentRun(CreatedRecord, Base):
    __tablename__ = 'agent_runs'
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    negotiation_id: Mapped[int] = mapped_column(ForeignKey('negotiations.id'), index=True)
    message_id: Mapped[int | None] = mapped_column(ForeignKey('messages.id'), unique=True)
    trigger: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default='queued')
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    allowed_tools: Mapped[list] = mapped_column(JSON)
    credential_hash: Mapped[str | None] = mapped_column(String(64))
    calls: Mapped[int] = mapped_column(default=0)
    effects: Mapped[int] = mapped_column(default=0)
    last_call_hash: Mapped[str | None] = mapped_column(String(64))
    # Offer-verdict count when this run's first context was served. The buyer-price
    # decision is computed from it, so refused attempts in the run cannot lower the step.
    served_verdicts: Mapped[int | None] = mapped_column(default=None)


class BuyerBudget(Base):
    __tablename__ = 'buyer_budgets'
    buyer_id: Mapped[int] = mapped_column(ForeignKey('users.id'), primary_key=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey('listings.id'), primary_key=True)
    verdicts: Mapped[int] = mapped_column(default=0)
    last_offer_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_hold_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InventoryReservation(Base):
    __tablename__ = 'inventory_reservations'
    listing_id: Mapped[int] = mapped_column(ForeignKey('listings.id'), primary_key=True)
    hold_id: Mapped[int] = mapped_column(ForeignKey('holds.id'))
    buyer_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BuyerConfirmation(Base):
    __tablename__ = 'buyer_confirmations'
    offer_id: Mapped[int] = mapped_column(ForeignKey('offers.id'), primary_key=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    terms_hash: Mapped[str] = mapped_column(String(64))
    token: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class IdempotencyRecord(Base):
    __tablename__ = 'idempotency_records'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict] = mapped_column(JSON)


class ListingProposal(CreatedRecord, Base):
    __tablename__ = 'listing_proposals'
    id: Mapped[int] = mapped_column(primary_key=True)
    negotiation_id: Mapped[int] = mapped_column(ForeignKey('negotiations.id'))
    listing_id: Mapped[int] = mapped_column(ForeignKey('listings.id'))
    listing_version: Mapped[int]
    changes: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default='pending')


class PauseScope(Base):
    __tablename__ = 'pause_scopes'
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    paused: Mapped[bool] = mapped_column(default=True)


class Refund(CreatedRecord, Base):
    __tablename__ = 'refunds'
    id: Mapped[int] = mapped_column(primary_key=True)
    deal_id: Mapped[int] = mapped_column(ForeignKey('deals.id'), unique=True)
    reason: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20), default='finance_pending')
    approved_by: Mapped[int | None] = mapped_column(ForeignKey('users.id'))


class MarketplacePolicy(CreatedRecord, Base):
    """Admin-authored marketplace policy text (trusted RAG source)."""
    __tablename__ = 'marketplace_policies'
    id: Mapped[int] = mapped_column(primary_key=True)
    section: Mapped[str] = mapped_column(String(80), unique=True)
    title: Mapped[str] = mapped_column(String(150))
    body: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(default=1)


class RagIngestionJob(Base):
    __tablename__ = 'rag_ingestion_jobs'
    listing_id: Mapped[int] = mapped_column(ForeignKey('listings.id', ondelete='CASCADE'), primary_key=True)
    listing_version: Mapped[int]
    attempts: Mapped[int]
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RagChunk(CreatedRecord, Base):
    """One retrievable chunk (D3). Raw seller text never leaves this table;
    the agent only ever sees `fields`, the quarantined extraction."""
    __tablename__ = 'rag_chunks'
    id: Mapped[int] = mapped_column(primary_key=True)
    source_type: Mapped[str] = mapped_column(String(30))
    source_ref: Mapped[str] = mapped_column(String(80))
    trust: Mapped[str] = mapped_column(String(30))
    listing_id: Mapped[int | None] = mapped_column(ForeignKey('listings.id'), index=True)
    seller_id: Mapped[int | None] = mapped_column(ForeignKey('users.id'), index=True)
    listing_version: Mapped[int | None]
    policy_id: Mapped[int | None] = mapped_column(ForeignKey('marketplace_policies.id'))
    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    fields: Mapped[dict] = mapped_column(JSON)
    flagged: Mapped[bool] = mapped_column(default=False)
    flags: Mapped[list] = mapped_column(JSON)
    embedding: Mapped[bytes] = mapped_column(LargeBinary)
    embedding_model: Mapped[str] = mapped_column(String(120))


class AgentHistoryEvent(CreatedRecord, Base):
    """Per-negotiation agent memory (M1: buyer turns and tool receipts only).

    Never holds retrieval results, raw tool output, model reasoning or credentials;
    the bridge validates every event's shape before storing it."""
    __tablename__ = 'agent_history_events'
    id: Mapped[int] = mapped_column(primary_key=True)
    negotiation_id: Mapped[int] = mapped_column(ForeignKey('negotiations.id'), index=True)
    run_id: Mapped[str] = mapped_column(String(36))
    kind: Mapped[str] = mapped_column(String(20))
    payload: Mapped[dict] = mapped_column(JSON)


class BuyerImage(CreatedRecord, Base):
    """Legacy buyer uploads retained for migration compatibility; never served."""
    __tablename__ = 'buyer_images'
    id: Mapped[int] = mapped_column(primary_key=True)
    negotiation_id: Mapped[int] = mapped_column(ForeignKey('negotiations.id'), index=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    sha256: Mapped[str] = mapped_column(String(64))
    mime: Mapped[str] = mapped_column(String(20))
    size_bytes: Mapped[int]
    data: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(String(20))      # ok | quarantined
    flags: Mapped[list] = mapped_column(JSON)
    facts: Mapped[dict | None] = mapped_column(JSON)
    facts_hash: Mapped[str | None] = mapped_column(String(64))
    vision_model: Mapped[str | None] = mapped_column(String(120))
    extractor: Mapped[str | None] = mapped_column(String(120))


class SellerImage(CreatedRecord, Base):
    """A seller's listing image (E-02). The bytes never reach the agent: the tool-less
    vision model describes it and C-32 screening reduces that to facts (`facts`)."""
    __tablename__ = 'seller_images'
    id: Mapped[int] = mapped_column(primary_key=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey('listings.id'), index=True)
    listing_version: Mapped[int]
    seller_id: Mapped[int] = mapped_column(ForeignKey('users.id'), index=True)
    sha256: Mapped[str] = mapped_column(String(64))
    mime: Mapped[str] = mapped_column(String(20))
    size_bytes: Mapped[int]
    data: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(String(20))      # ok | quarantined
    flags: Mapped[list] = mapped_column(JSON)
    facts: Mapped[dict | None] = mapped_column(JSON)
    facts_hash: Mapped[str | None] = mapped_column(String(64))
    vision_model: Mapped[str | None] = mapped_column(String(120))
    extractor: Mapped[str | None] = mapped_column(String(120))
