"""Durable, coalesced listing work. The Docker worker consumes these rows."""
from datetime import timedelta
import logging

from sqlalchemy import select

from ..models import RagIngestionJob, now
from ..services.audit import lock_market

log = logging.getLogger(__name__)


def enqueue(db, listing_id, version):
    # Callers already hold the marketplace lock in the listing transaction.
    job = db.get(RagIngestionJob, listing_id)
    if job is None:
        db.add(RagIngestionJob(listing_id=listing_id, listing_version=version,
                               attempts=0, available_at=now()))
    elif version > job.listing_version:
        job.listing_version = version
        job.attempts = 0
        job.available_at = now()


def process_next(pipeline):
    with pipeline.sessions() as db:
        job = db.scalar(select(RagIngestionJob).where(RagIngestionJob.available_at <= now())
                        .order_by(RagIngestionJob.available_at, RagIngestionJob.listing_id).limit(1))
        if job is None:
            return False
        listing_id, version = job.listing_id, job.listing_version

    failed = False
    try:
        pipeline.ingest_listing(listing_id, version)
    except Exception:
        failed = True
        log.exception('Listing ingestion failed for listing %s version %s', listing_id, version)

    with pipeline.sessions.begin() as db:
        lock_market(db)
        job = db.get(RagIngestionJob, listing_id)
        if job is not None and job.listing_version == version:
            if failed:
                job.attempts += 1
                job.available_at = now() + timedelta(seconds=min(300, 2 ** min(job.attempts, 9)))
            else:
                db.delete(job)
    return True
