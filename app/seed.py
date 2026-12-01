"""Synthetic records for the local development database."""

from .models import Listing, SellerRule, Settings, User
from sqlalchemy import text


def seed_demo_data(db):
    from .services.audit import actor_context
    db.info['actor']={'kind':'seed'}
    actor_context(db)
    if db.get(Settings, 1) is None:
        db.add(Settings(id=1))
        db.flush()
    # Preserve existing demo activity on subsequent starts.
    if db.get(User, 1) is not None:
        return
    db.add_all([
        User(id=1, name='Demo Buyer', role='buyer'),
        User(id=2, name='Demo Seller', role='seller'),
        User(id=3, name='Demo Admin', role='admin'),
        User(id=4, name='Demo Finance', role='finance'),
        User(id=5, name='Second Buyer', role='buyer'),
    ])
    db.flush()
    db.add_all([
        Listing(id=1, seller_id=2, title='Vintage Camera',
                description='Synthetic demo camera', price_cents=30000, stock=1),
        Listing(id=2, seller_id=2, title='Lens',
                description='Synthetic demo lens', price_cents=35000, stock=1),
    ])
    db.flush()
    db.add_all([
        SellerRule(listing_id=1, reserve_cents=24000,
                   max_discount_percent=15, free_shipping=True),
        SellerRule(listing_id=2, reserve_cents=28000, max_discount_percent=20),
    ])
    db.flush()
    # Explicit demo IDs do not advance PostgreSQL identity sequences.
    if db.bind.dialect.name == 'postgresql':
        for table in ('users', 'listings', 'settings'):
            db.execute(text(
                f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                f"(SELECT MAX(id) FROM {table}), true)"
            ))
    db.commit()
