from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, JSON, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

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
    status: Mapped[str] = mapped_column(String(30), default='active')


class SellerRule(Base):
    __tablename__ = 'seller_rules'
    listing_id: Mapped[int] = mapped_column(ForeignKey('listings.id'), primary_key=True)
    reserve_cents: Mapped[int]
    max_discount_percent: Mapped[int]
    free_shipping: Mapped[bool] = mapped_column(default=False)
    version: Mapped[int] = mapped_column(default=1)


class Negotiation(CreatedRecord, Base):
    __tablename__ = 'negotiations'
    id: Mapped[int] = mapped_column(primary_key=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    seller_id: Mapped[int] = mapped_column(ForeignKey('users.id'))
    listing_id: Mapped[int] = mapped_column(ForeignKey('listings.id'))
    state: Mapped[str] = mapped_column(String(30), default='qa')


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


class Hold(Base):
    __tablename__ = 'holds'
    id: Mapped[int] = mapped_column(primary_key=True)
    offer_id: Mapped[int] = mapped_column(ForeignKey('offers.id'))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Deal(CreatedRecord, Base):
    __tablename__ = 'deals'
    id: Mapped[int] = mapped_column(primary_key=True)
    offer_id: Mapped[int] = mapped_column(ForeignKey('offers.id'), unique=True)
    price_cents: Mapped[int]
    status: Mapped[str] = mapped_column(String(30))
    payment_status: Mapped[str] = mapped_column(String(30), default='not_started')


class Event(Base):
    __tablename__ = 'events'
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(80))
    details: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Settings(Base):
    __tablename__ = 'settings'
    id: Mapped[int] = mapped_column(primary_key=True)
    agent_paused: Mapped[bool] = mapped_column(default=False)
