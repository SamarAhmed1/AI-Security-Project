"""Wire the RAG pipeline into the app when RAG_ENABLED=1.

Off by default so existing tests and teammates' setups keep the mock ingestion.
"""
import os

from ..integrations import ports
from .embeddings import from_env
from .extraction import from_env as extractor_from_env
from .vision import from_env as vision_from_env

pipeline = None


def configure(session_factory, embedder=None, vision=None, extractor=None, *, install_hooks=True):
    global pipeline
    from .pipeline import RagPipeline
    if pipeline is not None:
        pipeline.uninstall()
    pipeline = RagPipeline(session_factory, embedder or from_env(), vision if vision is not None else vision_from_env(),
                           extractor if extractor is not None else extractor_from_env())
    if install_hooks:
        pipeline.install()
        ports.ingestion = pipeline
    return pipeline


def configure_from_env(session_factory):
    if os.getenv('RAG_ENABLED') == '1':
        return configure(session_factory, install_hooks=not worker_url())
    return None


def worker_url():
    return os.getenv('RAG_WORKER_URL', '').rstrip('/')


def schedule_listing(db, listing_id, version):
    if worker_url():
        from .jobs import enqueue
        enqueue(db, listing_id, version)
    else:
        ports.ingestion.listing_changed(listing_id, version)


def reset():
    global pipeline
    if pipeline is not None:
        pipeline.uninstall()
    pipeline = None
    ports.ingestion = ports.MockIngestion()
