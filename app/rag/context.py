"""RAG output in the shape the harness expects from POST /internal/agent/context.

The harness (digital_bazaar_harness/harness.py) keeps these keys from the
context response: listing_public, other_listings, extracted_reference,
policy_decisions, seller_image_descriptions, manifest. This module fills
`extracted_reference` and the RAG part of `manifest`. Whoever builds the
context endpoint merges this into the response:

    from app.rag.context import build_reference
    response = {..., **build_reference(db, listing_id=..., seller_id=..., buyer_message=...,
                                       negotiation_id=...)}

listing_id / seller_id / negotiation_id must come from the verified run
credential, never from the request body.

- `extracted_reference` goes to the model: quarantined fixed fields only.
- The `rag_retrieved` audit event is added to `db` but not committed: the
  endpoint must commit (or the event is lost with the rollback).
- `manifest` is NOT sent to the model; the harness attaches it to its audit
  events. It carries what SO6 needs: which chunks, which versions, which hashes.
"""
from ..services.audit import record
from . import runtime

# Seller chunks reach the model as `facts` (C-32 extraction) when the Dual-LLM is on;
# trusted policy chunks keep `text`. A chunk only carries the keys it has.
MODEL_FIELDS = ('source', 'trust', 'listing_id', 'text', 'truncated', 'facts', 'extractor')


def build_reference(db, *, listing_id: int, seller_id: int, buyer_message: str,
                    negotiation_id: int | None = None) -> dict:
    pipeline = runtime.pipeline
    if pipeline is None:
        return {'extracted_reference': [],
                'manifest': {'rag': {'enabled': False, 'chunks': []}}}
    found = pipeline.retrieve(db, listing_id=listing_id, seller_id=seller_id, query=buyer_message or '')
    manifest = {'rag': {
        'enabled': True,
        'embedding_model': pipeline.embedder.name,
        'extractor': pipeline.extractor.name if pipeline.extractor else None,
        'chunks': [{'chunk_id': row['chunk_id'], 'source_ref': row['source_ref'],
                    'listing_id': row['listing_id'], 'listing_version': row['listing_version'],
                    'content_hash': row['content_hash'], 'score': row['score'],
                    'extractor': row.get('extractor'), 'facts_hash': row.get('facts_hash')} for row in found],
    }}
    if found:
        record(db, 'rag_retrieved', negotiation_id=negotiation_id, listing_id=listing_id,
               chunks=manifest['rag']['chunks'], embedding_model=pipeline.embedder.name)
    projected = []
    for row in found:
        keys = (('source', 'trust', 'listing_id', 'facts', 'extractor')
                if pipeline.extractor is not None and row['trust'] == 'untrusted_seller' else MODEL_FIELDS)
        projected.append({key: row[key] for key in keys if key in row})
    return {'extracted_reference': projected,
            'manifest': manifest}
