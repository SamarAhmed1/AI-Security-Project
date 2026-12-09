"""Docker RAG worker: consume committed text jobs and process private photo requests."""
import asyncio
from contextlib import asynccontextmanager, suppress
import logging
from os import getenv
from secrets import compare_digest

from fastapi import FastAPI, HTTPException, Request
from sqlalchemy import text

from ..database import Session
from . import db_access, images, runtime
from .jobs import process_next
from .vision import MAX_IMAGE_BYTES

log = logging.getLogger(__name__)


async def poll(pipeline):
    while True:
        try:
            if await asyncio.to_thread(process_next, pipeline):
                continue
        except Exception:
            log.exception('Could not process the RAG queue')
        await asyncio.sleep(1)


@asynccontextmanager
async def lifespan(app):
    app.state.worker_key = getenv('RAG_WORKER_KEY', '')
    if not app.state.worker_key:
        raise RuntimeError('RAG_WORKER_KEY is required')
    if db_access.restricted():
        with Session() as db:
            if db.scalar(text('SELECT current_user')) != 'bazaar_ingestion':
                raise RuntimeError('The ingestion worker must use its restricted PostgreSQL role')
            db.execute(text('SELECT 1 FROM public.rag_ingestion_jobs LIMIT 1'))
    pipeline = runtime.configure(Session, install_hooks=False)
    task = asyncio.create_task(poll(pipeline))
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.get('/health')
def health():
    return {'status': 'ok'}


@app.post('/photo')
async def photo(request: Request):
    supplied_key = request.headers.get('x-rag-worker-key', '').encode()
    if not compare_digest(supplied_key, request.app.state.worker_key.encode()):
        raise HTTPException(403, 'Invalid ingestion credential')
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_IMAGE_BYTES:
            raise HTTPException(413, 'Photo is too large')
        data.extend(chunk)
    try:
        result = await asyncio.to_thread(images.prepare, bytes(data), request.headers.get('content-type', ''))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    del result['data']
    return result
