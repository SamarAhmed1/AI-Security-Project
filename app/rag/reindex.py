"""Rebuild every chunk (after changing the embedder or recovering from a failed
ingestion):  python -m app.rag.reindex"""
from ..database import Session, engine, upgrade_database
from .runtime import configure


def main():
    upgrade_database(engine)
    pipeline = configure(Session)
    pipeline.reindex_all()
    print(f'Reindexed with {pipeline.embedder.name}.')


if __name__ == '__main__':
    main()
