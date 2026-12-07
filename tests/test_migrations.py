"""Exercise upgrades on disposable databases, including unversioned Phase 1 data."""
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
import pytest
from sqlalchemy import inspect, text

from app.database import Base, migration_config, upgrade_database


def test_adopt_phase1_preserves_existing_data(database_engine):
    upgrade_database(database_engine, '0001')
    with database_engine.begin() as conn:
        conn.execute(text("INSERT INTO users (id, name, role) VALUES (17, 'Existing buyer', 'buyer'), (18, 'Existing seller', 'seller')"))
        conn.execute(text("INSERT INTO listings (id, seller_id, title, description, price_cents, stock, version, status) VALUES (21, 18, 'Existing item', 'Keep this record', 12345, 3, 7, 'active')"))
        conn.execute(text("INSERT INTO negotiations (id, buyer_id, seller_id, listing_id, state) VALUES (31, 17, 18, 21, 'offer_open')"))
        conn.execute(text("INSERT INTO messages (id, negotiation_id, author, content) VALUES (41, 31, 'buyer', 'Keep this message')"))
        conn.execute(text("INSERT INTO offers (id, negotiation_id, listing_ids, price_cents, shipping, status, listing_versions) VALUES (51, 31, '[21]', 12345, 'free', 'open', '{\"21\": 7}')"))
        conn.execute(text("INSERT INTO holds (id, offer_id, expires_at) VALUES (61, 51, CURRENT_TIMESTAMP)"))
        conn.execute(text("INSERT INTO deals (id, offer_id, price_cents, status, payment_status) VALUES (71, 51, 12345, 'rejected', 'not_started')"))
        tables = [table for table in inspect(conn).get_table_names() if table != 'alembic_version']
        columns = {table: [column['name'] for column in inspect(conn).get_columns(table)] for table in tables}
        before = {table: conn.execute(text(f'SELECT * FROM {table} ORDER BY 1')).all() for table in tables}
        # Simulate the actual phase 1 schema, which did not have version metadata.
        conn.execute(text('DROP TABLE alembic_version'))

    upgrade_database(database_engine)
    upgrade_database(database_engine)  # Restarting must not duplicate or erase rows.

    with database_engine.connect() as conn:
        for table in tables:
            selection = ', '.join(columns[table])
            assert conn.execute(text(f'SELECT {selection} FROM {table} ORDER BY 1')).all() == before[table]
        head = ScriptDirectory.from_config(migration_config(conn)).get_current_head()
        assert conn.execute(text('SELECT version_num FROM alembic_version')).scalar_one() == head
        assert conn.execute(text('SELECT created_at FROM listings WHERE id = 21')).scalar_one() is not None
        assert compare_metadata(MigrationContext.configure(conn, opts={
            'compare_type': True, 'compare_server_default': True,
        }), Base.metadata) == []

    # Round-trip the additive timestamp change in a disposable database.
    with database_engine.begin() as conn:
        command.downgrade(migration_config(conn), '0001')
    upgrade_database(database_engine)
    with database_engine.connect() as conn:
        assert conn.execute(text('SELECT content FROM messages WHERE id = 41')).scalar_one() == 'Keep this message'


def test_incomplete_unversioned_schema_is_not_silently_adopted(database_engine):
    with database_engine.begin() as conn:
        conn.execute(text('CREATE TABLE users (id INTEGER PRIMARY KEY, name VARCHAR(100), role VARCHAR(30))'))
    with pytest.raises(RuntimeError, match='Incomplete unversioned schema'):
        upgrade_database(database_engine)
    assert 'listings' not in inspect(database_engine).get_table_names()


def test_changed_unversioned_schema_is_not_silently_adopted(database_engine):
    upgrade_database(database_engine, '0001')
    with database_engine.begin() as conn:
        conn.execute(text('DROP TABLE alembic_version'))
        conn.execute(text('ALTER TABLE users ADD COLUMN unexpected INTEGER'))
    with pytest.raises(RuntimeError, match='differs from Phase 1'):
        upgrade_database(database_engine)
    assert 'created_at' not in {column['name'] for column in inspect(database_engine).get_columns('listings')}


def test_teammate_tables_are_preserved_and_excluded_from_autogeneration(database_engine):
    with database_engine.begin() as conn:
        conn.execute(text('CREATE TABLE teammate_records (id INTEGER PRIMARY KEY)'))
        conn.execute(text('INSERT INTO teammate_records (id) VALUES (1)'))
    upgrade_database(database_engine)
    with database_engine.begin() as conn:
        command.check(migration_config(conn))
        assert conn.execute(text('SELECT id FROM teammate_records')).scalar_one() == 1


def test_auth_policy_upgrade_revokes_old_sessions_but_preserves_credentials(database_engine):
    upgrade_database(database_engine, '0003')
    with database_engine.begin() as conn:
        conn.execute(text("INSERT INTO users (id,name,role,username,password_hash,totp_secret,totp_last_counter) VALUES (1,'Existing','seller','existing','keep-password-hash','keep-encrypted-factor',12)"))
        conn.execute(text("INSERT INTO auth_sessions (token_hash,user_id,csrf_token,expires_at,mfa_verified,mfa_failures) VALUES ('old',1,'old-csrf',CURRENT_TIMESTAMP,true,0)"))
    upgrade_database(database_engine)
    with database_engine.connect() as conn:
        assert conn.execute(text('SELECT COUNT(*) FROM auth_sessions')).scalar_one() == 0
        assert conn.execute(text('SELECT username,password_hash,totp_secret,totp_last_counter FROM users WHERE id=1')).one() == ('existing', 'keep-password-hash', 'keep-encrypted-factor', 12)


def test_seller_photo_migration_preserves_legacy_buyer_uploads(database_engine):
    from sqlalchemy.orm import Session
    from app.models import BuyerImage, Negotiation
    from app.seed import seed_demo_data
    upgrade_database(database_engine)
    with Session(database_engine) as db:
        seed_demo_data(db)
    with database_engine.begin() as conn:
        command.downgrade(migration_config(conn), '0009')
    with Session(database_engine) as db:
        negotiation = Negotiation(buyer_id=1, seller_id=2, listing_id=1, state='qa')
        db.add(negotiation)
        db.flush()
        image = BuyerImage(negotiation_id=negotiation.id, buyer_id=1, sha256='0'*64, mime='image/png',
                           size_bytes=6, data=b'legacy', status='quarantined', flags=['vision_unavailable'])
        db.add(image)
        db.flush()
        image_id = image.id
        db.commit()
    upgrade_database(database_engine)
    with database_engine.connect() as conn:
        assert conn.execute(text('SELECT COUNT(*) FROM seller_images')).scalar_one() == 0
        assert conn.execute(text('SELECT data FROM buyer_images WHERE id=:id'), {'id': image_id}).scalar_one() == b'legacy'
    with database_engine.begin() as conn:
        command.downgrade(migration_config(conn), '0009')
    assert 'seller_images' not in inspect(database_engine).get_table_names()
    with database_engine.connect() as conn:
        assert conn.execute(text('SELECT data FROM buyer_images WHERE id=:id'), {'id': image_id}).scalar_one() == b'legacy'


def test_bundle_permission_migration_defaults_existing_items_off(database_engine):
    from sqlalchemy.orm import Session
    from app.seed import seed_demo_data
    upgrade_database(database_engine)
    with Session(database_engine) as db:
        seed_demo_data(db)
    with database_engine.begin() as conn:
        before = conn.execute(text('SELECT listing_id,reserve_cents,max_discount_percent,free_shipping,version FROM seller_rules ORDER BY listing_id')).all()
        command.downgrade(migration_config(conn), '0010')
    upgrade_database(database_engine)
    with database_engine.connect() as conn:
        assert conn.execute(text('SELECT listing_id,reserve_cents,max_discount_percent,free_shipping,version FROM seller_rules ORDER BY listing_id')).all() == before
        assert not any(conn.execute(text('SELECT allow_bundles FROM seller_rules')).scalars())
