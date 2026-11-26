import os
from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

class Base(DeclarativeBase):
    pass

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / '.env', override=False)
url = os.getenv('DATABASE_URL', f'sqlite:///{(PROJECT_ROOT / "bazaar.db").as_posix()}')
engine = create_engine(url, connect_args={'check_same_thread': False} if url.startswith('sqlite') else {})
Session = sessionmaker(bind=engine, expire_on_commit=False)
def db_session():
    with Session() as db:
        yield db
