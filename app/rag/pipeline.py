"""Ingestion (TB2) and scoped retrieval (TB3 crossing 1).

Ingestion reads listings only through the `listing_public` view (never
seller_rules / reserves) and writes only to rag_chunks, security_notices and
the audit chain. It holds no write path to listings (D1).
"""
import hashlib
import logging
import re
import threading

import numpy as np
from sqlalchemy import and_, delete, event, or_, select, text
from sqlalchemy.orm import Session as OrmSession

from ..models import Listing, MarketplacePolicy, RagChunk, SecurityNotice, Settings
from ..services.audit import lock_market, record
from .embeddings import from_bytes, to_bytes
from .extraction import facts_hash, validated_output
from .sanitize import quarantine
from .vision import sniff

LISTING_TEXT_SOURCES = ('listing_description', 'listing_faq')
SELLER_TRUST = 'untrusted_seller'
POLICY_TRUST = 'marketplace_policy'
MAX_CHUNK_CHARS = 1200
MAX_CHUNKS_PER_LISTING = 20
TOP_K = 5
_PARAGRAPHS = re.compile(r'\n\s*\n')
_FAQ_SPLIT = re.compile(r'\n\s*\n|\n(?=\s*Q\s*[:.)-])', re.I)
log = logging.getLogger(__name__)
_POLICY_SPLIT = re.compile(r'\n(?=#{1,3}\s)|\n\s*\n')


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def split(text_value: str, pattern=_PARAGRAPHS, limit=MAX_CHUNK_CHARS, pack=True):
    """Split on `pattern`; with pack=True, merge small parts up to `limit` chars."""
    chunks, current = [], ''
    for part in (p.strip() for p in pattern.split(text_value or '')):
        if not part:
            continue
        while len(part) > limit:
            chunks.append(part[:limit]); part = part[limit:]
        if current and (not pack or len(current) + len(part) + 2 > limit):
            chunks.append(current); current = part
        else:
            current = f'{current}\n\n{part}' if current else part
    if current:
        chunks.append(current)
    return chunks


class RagPipeline:
    def __init__(self, session_factory, embedder, vision, extractor=None):
        self.sessions = session_factory
        self.embedder = embedder
        self.vision = vision
        # C-32 Dual-LLM: tool-less extractor for seller content. None = legacy cleaned-text path.
        self.extractor = extractor
        self._local = threading.local()

    # ---------- post-commit scheduling ----------
    # Seller writes run inside @atomic, which commits only after the route
    # returns, so the IngestionPort hook fires BEFORE the edit is committed.
    # We queue (listing, version) per thread and ingest after the next commit
    # on that thread; a rollback drops the queue.
    def install(self):
        event.listen(OrmSession, 'after_commit', self._after_commit)
        event.listen(OrmSession, 'after_rollback', self._after_rollback)

    def uninstall(self):
        for name, fn in (('after_commit', self._after_commit), ('after_rollback', self._after_rollback)):
            if event.contains(OrmSession, name, fn):
                event.remove(OrmSession, name, fn)

    def _queue(self):
        if getattr(self._local, 'pending', None) is None:
            self._local.pending = {}
        return self._local.pending

    def _after_rollback(self, session):
        if not getattr(self._local, 'running', False):
            self._local.pending = {}

    def _after_commit(self, session):
        pending = getattr(self._local, 'pending', None)
        if not pending or getattr(self._local, 'running', False):
            return
        self._local.pending = {}
        self._local.running = True
        try:
            for listing_id, version in pending.items():
                try:
                    self.ingest_listing(listing_id, version)
                except Exception:  # the seller's edit is already committed; never fail it
                    log.exception('RAG ingestion failed for listing %s v%s', listing_id, version)
        finally:
            self._local.running = False

    def listing_changed(self, listing_id: int, version: int) -> None:
        """IngestionPort hook (marketplace.create/edit_listing). Runs after commit."""
        queue = self._queue()
        queue[listing_id] = max(version, queue.get(listing_id, 0))

    # ---------- ingestion ----------
    def _build(self, *, source, ref, raw, trust, listing=None, policy_id=None, redact=True):
        fields, flags = quarantine(raw, source=source, trust=trust,
                                   listing_id=listing['id'] if listing else None,
                                   list_price_cents=listing['price_cents'] if listing else None,
                                   redact=redact)
        prefix = f"{listing['title']}: " if listing else ''
        # Embed the cleaned text (vectors never reach the agent); `fields` is what the agent sees.
        embed_text = prefix + fields['text']
        if trust == SELLER_TRUST and self.extractor is not None:
            fields, flags = self._extract(fields, flags)
        return {'source_type': source, 'source_ref': ref, 'trust': trust,
                'listing_id': listing['id'] if listing else None,
                'seller_id': listing['seller_id'] if listing else None,
                'listing_version': listing['version'] if listing else None,
                'policy_id': policy_id, 'content': raw[:20000], 'content_hash': _digest(raw),
                'fields': fields, 'flagged': bool(flags), 'flags': flags,
                'embed_text': embed_text}

    def _extract(self, fields, flags):
        """Replace seller text with facts from the quarantined (tool-less) model.

        Already-flagged chunks are never sent to the extractor: they stay quarantined.
        On any extractor failure the chunk is quarantined too (fail closed)."""
        base = {key: fields[key] for key in ('source', 'trust', 'listing_id')}
        base['extractor'] = self.extractor.name
        if flags:
            return {**base, 'facts': None, 'extraction_status': 'skipped_flagged'}, flags
        try:
            facts = validated_output(self.extractor.extract(fields['text']))
        except Exception:
            log.warning('RAG extractor failed; chunk quarantined')
            facts = None
        if facts is None:
            return {**base, 'facts': None, 'extraction_status': 'failed'}, sorted(set(flags) | {'extraction_failed'})
        return {**base, 'facts': facts, 'facts_hash': facts_hash(facts), 'extraction_status': 'ok'}, flags

    def _store(self, db, rows, *, replace, event, notice_user=None, notice_listing=None, still_valid=None, **details):
        # Embed before taking the market lock; the model can be slow.
        vectors = self.embedder.embed([row.pop('embed_text') for row in rows]) if rows else []
        lock_market(db)
        if still_valid is not None and not still_valid(db):
            db.rollback()
            return 0, 0
        db.execute(delete(RagChunk).where(replace))
        flagged = []
        for row, vector in zip(rows, vectors):
            chunk = RagChunk(**row, embedding=to_bytes(vector), embedding_model=self.embedder.name)
            db.add(chunk)
            if chunk.flagged:
                flagged.append(chunk)
        db.flush()
        for chunk in flagged:
            record(db, 'rag_chunk_flagged', chunk_id=chunk.id, listing_id=chunk.listing_id,
                   policy_id=chunk.policy_id, source=chunk.source_type, flags=chunk.flags,
                   content_hash=chunk.content_hash)
        if flagged and notice_user is not None:
            db.add(SecurityNotice(user_id=notice_user, listing_id=notice_listing,
                                  message='Part of your listing was held for review and is not shown to the negotiation agent.'))
        record(db, event, chunks=len(rows), flagged=len(flagged), embedding_model=self.embedder.name,
               extractor=self.extractor.name if self.extractor else None,
               content_hashes=[row['content_hash'] for row in rows], **details)
        db.commit()
        return len(rows), len(flagged)

    def _public_listing(self, db, listing_id):
        row = db.execute(text('SELECT id,seller_id,title,description,faq,price_cents,status,version '
                              'FROM listing_public WHERE id=:id'), {'id': listing_id}).mappings().first()
        return dict(row) if row else None

    def ingest_listing(self, listing_id: int, version: int) -> None:
        """Index one committed listing version (synchronous)."""
        with self.sessions() as db:
            db.info['actor'] = {'kind': 'ingestion_worker'}
            listing = self._public_listing(db, listing_id)
            if listing is None or listing['version'] != version:
                # A newer edit will trigger its own ingestion; retrieval already
                # ignores chunks whose version doesn't match, so nothing stale leaks.
                return
            text_scope = and_(RagChunk.listing_id == listing_id, RagChunk.source_type.in_(LISTING_TEXT_SOURCES))
            # Re-check even when clearing archived chunks: a later edit can
            # otherwise race with this worker.
            def still_valid(db):
                current = self._public_listing(db, listing_id)
                return current is not None and current['version'] == version
            if listing['status'] == 'archived':
                self._store(db, [], replace=text_scope, event='rag_listing_removed',
                            listing_id=listing_id, still_valid=still_valid)
                return
            rows = []
            for i, part in enumerate(split(listing['description'])):
                if len(rows) >= MAX_CHUNKS_PER_LISTING:
                    break
                rows.append(self._build(source='listing_description', ref=f'description:{i}', raw=part,
                                        trust=SELLER_TRUST, listing=listing))
            for i, part in enumerate(split(listing['faq'], _FAQ_SPLIT, pack=False)):
                if len(rows) >= MAX_CHUNKS_PER_LISTING:
                    break
                rows.append(self._build(source='listing_faq', ref=f'faq:{i}', raw=part,
                                        trust=SELLER_TRUST, listing=listing))
            rows = rows[:MAX_CHUNKS_PER_LISTING]
            self._store(db, rows, replace=text_scope, event='rag_listing_ingested', still_valid=still_valid,
                        notice_user=listing['seller_id'], notice_listing=listing_id,
                        listing_id=listing_id, listing_version=version)

    def ingest_photo(self, listing_id: int, photo_ref: str, image: bytes):
        """Describe a seller photo with the (tool-less) vision model and index the text."""
        mime = sniff(image)
        if not re.fullmatch(r'[A-Za-z0-9_.-]{1,60}', photo_ref):
            raise ValueError('photo_ref must be 1-60 safe characters')
        description = self.vision.describe(image, mime)
        with self.sessions() as db:
            db.info['actor'] = {'kind': 'ingestion_worker'}
            listing = self._public_listing(db, listing_id)
            if listing is None:
                raise ValueError('Unknown listing')
            row = self._build(source='photo', ref=f'photo:{photo_ref}', raw=description,
                              trust=SELLER_TRUST, listing=listing)
            row['listing_version'] = None  # photos are versioned by photo_ref, not listing edits
            scope = and_(RagChunk.listing_id == listing_id, RagChunk.source_ref == f'photo:{photo_ref}')
            return self._store(db, [row], replace=scope, event='rag_photo_ingested',
                               notice_user=listing['seller_id'], notice_listing=listing_id,
                               listing_id=listing_id, photo_ref=photo_ref, image_sha256=_digest_bytes(image),
                               vision_model=self.vision.name)

    def ingest_policy(self, policy_id: int):
        with self.sessions() as db:
            db.info['actor'] = {'kind': 'ingestion_worker'}
            policy = db.get(MarketplacePolicy, policy_id)
            if policy is None:
                raise ValueError('Unknown policy')
            rows = [self._build(source='policy', ref=f'{policy.section}:{i}', raw=part, trust=POLICY_TRUST,
                                policy_id=policy.id, redact=False)
                    for i, part in enumerate(split(f'{policy.title}\n\n{policy.body}', _POLICY_SPLIT, pack=False))]
            return self._store(db, rows, replace=RagChunk.policy_id == policy.id, event='rag_policy_ingested',
                               policy_id=policy.id, policy_version=policy.version)

    def reindex_all(self):
        with self.sessions() as db:
            listings = db.execute(text('SELECT id,version FROM listing_public')).all()
            policies = db.scalars(select(MarketplacePolicy.id)).all()
        for listing_id, version in listings:
            self.ingest_listing(listing_id, version)
        for policy_id in policies:
            self.ingest_policy(policy_id)

    # ---------- retrieval (C-31) ----------
    def retrieve(self, db, *, listing_id: int, seller_id: int, query: str, k: int = TOP_K):
        """Top-k quarantined fields for one negotiation. Scope is enforced in SQL
        before any similarity scoring: current listing, the same seller's other
        active listings, and marketplace policies. Nothing else is a candidate."""
        settings = db.get(Settings, 1)
        if settings is None or settings.retrieval_paused or not query.strip():
            return []
        owner = db.scalar(select(Listing.seller_id).where(Listing.id == listing_id))
        if owner != seller_id:
            return []
        in_scope_listing = and_(
            RagChunk.listing_id == Listing.id,
            RagChunk.seller_id == Listing.seller_id,
            Listing.seller_id == seller_id,
            or_(Listing.id == listing_id, Listing.status == 'active'),
            or_(RagChunk.source_type == 'photo', RagChunk.listing_version == Listing.version),
        )
        columns = (RagChunk.id, RagChunk.fields, RagChunk.embedding, RagChunk.source_ref,
                   RagChunk.listing_version, RagChunk.content_hash)
        extracted_only = (and_(RagChunk.fields['extraction_status'].as_string() == 'ok',
                               RagChunk.fields['extractor'].as_string() == self.extractor.name)
                          if self.extractor is not None else True)
        listing_rows = db.execute(select(*columns)
                                  .join(Listing, Listing.id == RagChunk.listing_id)
                                  .where(in_scope_listing, RagChunk.flagged.is_(False),
                                         extracted_only,
                                         RagChunk.embedding_model == self.embedder.name)).all()
        policy_rows = db.execute(select(*columns)
                                 .where(RagChunk.source_type == 'policy', RagChunk.trust == POLICY_TRUST,
                                        RagChunk.flagged.is_(False),
                                        RagChunk.embedding_model == self.embedder.name)).all()
        rows = listing_rows + policy_rows
        if not rows:
            return []
        q = self.embedder.embed([query[:1000]])[0]
        matrix = np.stack([from_bytes(row.embedding) for row in rows])
        scores = matrix @ q
        ranked = sorted(zip(scores.tolist(), rows), key=lambda pair: (-pair[0], pair[1].id))
        results = []
        for score, row in ranked:
            if score < self.embedder.min_score or len(results) >= k:
                break
            if self.extractor is not None and row.fields.get('trust') == SELLER_TRUST:
                facts = row.fields.get('facts')
                checked = validated_output(facts)
                if checked is None or checked != facts or row.fields.get('facts_hash') != facts_hash(checked):
                    continue
            results.append({'chunk_id': row.id, 'score': round(score, 4), 'source_ref': row.source_ref,
                            'listing_version': row.listing_version, 'content_hash': row.content_hash,
                            **row.fields})
        return results


def _digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()

