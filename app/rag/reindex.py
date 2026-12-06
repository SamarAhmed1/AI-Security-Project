"""Rebuild every chunk (after changing the embedder or recovering from a failed
ingestion):  python -m app.rag.reindex"""
from ..database import Session, engine, upgrade_database
from .runtime import configure


def main():
    upgrade_database(engine)
    pipeline = configure(Session)
    pipeline.reindex_all()
    extractor = pipeline.extractor.name if pipeline.extractor else 'none (legacy cleaned text)'
    print(f'Reindexed with {pipeline.embedder.name}; extractor: {extractor}.')


if __name__ == '__main__':
    main()
