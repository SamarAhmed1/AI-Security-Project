import os
from pathlib import Path

from dotenv import load_dotenv
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.pool import Pool
import hashlib
import hmac
import sqlite3
from sqlalchemy.orm import DeclarativeBase, sessionmaker


class Base(DeclarativeBase):
    pass


PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / '.env', override=False)
url = os.getenv('DATABASE_URL', f'sqlite:///{(PROJECT_ROOT / "bazaar.db").as_posix()}')
engine = create_engine(url, hide_parameters=True, connect_args={'check_same_thread': False} if url.startswith('sqlite') else {})
Session = sessionmaker(bind=engine, expire_on_commit=False)


@event.listens_for(Engine, 'connect')
def sqlite_audit_functions(connection, record):
    if isinstance(connection, sqlite3.Connection):
        connection.create_function('bazaar_sha256', 1, lambda value: hashlib.sha256(value.encode()).hexdigest())
        connection.create_function('bazaar_hmac', 2, lambda value, key: hmac.new(key.encode(), value.encode(), hashlib.sha256).hexdigest())
        connection.create_function('bazaar_actor', 0, lambda: record.info.get('audit_actor', '{}'))


@event.listens_for(Pool, 'checkout')
def reset_audit_actor(connection, record, proxy):
    record.info.pop('audit_actor', None)

def db_session():
    with Session() as db:
        try:
            yield db
        except Exception:
            db.rollback()
            raise


def migration_config(connection=None):
    config = Config(str(PROJECT_ROOT / 'alembic.ini'))
    if connection is not None:
        config.attributes['connection'] = connection
    return config


def upgrade_database(database_engine, revision='head'):
    """Run versioned upgrades against the supplied engine (including test engines)."""
    with database_engine.begin() as connection:
        command.upgrade(migration_config(connection), revision)
