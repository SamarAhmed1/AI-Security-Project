"""Rebuild every chunk (after changing the embedder or recovering from a failed
ingestion):  python -m app.rag.reindex"""
from ..database import Session, engine, upgrade_database
from .db_access import restricted
from .runtime import configure, worker_url


def main():
    if worker_url():
        raise SystemExit('Run this inside the ingestion container: docker compose exec ingestion python -m app.rag.reindex')
    if not restricted():
        upgrade_database(engine)
    pipeline = configure(Session, install_hooks=False)
    pipeline.reindex_all()
    extractor = pipeline.extractor.name if pipeline.extractor else 'none (legacy cleaned text)'
    print(f'Reindexed with {pipeline.embedder.name}; extractor: {extractor}.')


if __name__ == '__main__':
    main()
