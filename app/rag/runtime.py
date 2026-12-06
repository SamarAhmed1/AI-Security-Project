"""Wire the RAG pipeline into the app when RAG_ENABLED=1.

Off by default so existing tests and teammates' setups keep the mock ingestion.
"""
import os

from ..integrations import ports
from .embeddings import from_env
from .extraction import from_env as extractor_from_env
from .vision import MockVision

pipeline = None


def configure(session_factory, embedder=None, vision=None, extractor=None):
    global pipeline
    from .pipeline import RagPipeline
    if pipeline is not None:
        pipeline.uninstall()
    pipeline = RagPipeline(session_factory, embedder or from_env(), vision or MockVision(),
                           extractor if extractor is not None else extractor_from_env())
    pipeline.install()
    ports.ingestion = pipeline
    return pipeline


def configure_from_env(session_factory):
    if os.getenv('RAG_ENABLED') == '1':
        return configure(session_factory)
    return None


def reset():
    global pipeline
    if pipeline is not None:
        pipeline.uninstall()
    pipeline = None
    ports.ingestion = ports.MockIngestion()
