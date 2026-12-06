# RAG pipeline (R4)

Listing text, seller photos and marketplace policies → quarantined chunks → embeddings → scoped retrieval → `extracted_reference` + `manifest` for the harness's `/internal/agent/context` call.

## Files
| File | What it does |
|---|---|
| `sanitize.py` | Unicode folding, hidden-char/markup/link stripping, injection screening, reserve-leak redaction, quarantined extraction into fixed fields (C-32) |
| `embeddings.py` | `HashEmbedder` (offline, deterministic, default) and `MiniLMEmbedder` (pinned commit + SHA-256 + safetensors only) |
| `vision.py` | `VisionPort`, offline `MockVision`, and tool-less `OpenAIVision`; image type/size checks |
| `pipeline.py` | Ingestion (`listing_changed` hook → `ingest_listing`, `ingest_photo`, `ingest_policy`, `reindex_all`) and scoped `retrieve` (C-31) |
| `context.py` | `build_reference()`: RAG output in the harness context contract (`extracted_reference` for the model, `manifest` for audit) |
| `runtime.py` | `RAG_ENABLED=1` replaces `MockIngestion` at startup |
| `reindex.py` | `python -m app.rag.reindex` rebuilds everything |

## How it's wired
- `marketplace.create_listing/edit_listing` call `ports.ingestion.listing_changed(id, version)`. Those routes run under `@atomic`, so the hook fires *before* the seller's transaction commits. The pipeline queues the listing per thread and ingests it from a SQLAlchemy `after_commit` listener; a rollback drops the queue. Ingestion errors are logged and never fail the seller's (already committed) edit; retrieval stays fail-closed until a later edit or `reindex` succeeds.
- The harness (`harness` branch) calls `POST /internal/agent/context` and keeps `extracted_reference` and `manifest`. **That endpoint doesn't exist in the backend yet.** Whoever builds it merges in `build_reference(db, listing_id=..., seller_id=..., buyer_message=..., negotiation_id=...)`, taking the IDs from the verified run credential, and commits the session (the `rag_retrieved` audit event is added but not committed).
- `extracted_reference` items are `{source, trust, listing_id, text, truncated}`: quarantined fields only. `manifest.rag.chunks` has chunk id, source ref, listing version, content hash and score. The harness puts the manifest in its audit events and never sends it to the model (SO6).
- Ingestion reads listings only via the `listing_public` view (never `seller_rules`) and writes only to `rag_chunks`, `security_notices` and the audit chain. No write path to D1.

## Security behavior
- **Quarantine:** any chunk that matches an injection pattern or contains HTML is stored with `flagged=true`, never retrieved, logged as `rag_chunk_flagged`, and the seller gets a notice. Raw `content` never leaves the table; the agent only sees `fields`.
- **Reserve leakage (SO2):** sentences about a price floor and any money amount other than the list price are removed from seller text.
- **Scope (C-31):** filtered in SQL before scoring: the current listing, the same seller's *active* listings, and policies. A listing/seller mismatch returns nothing.
- **Staleness:** listing chunks must match the listing's current `version`; if ingestion fails or lags, nothing stale is served (fail closed).
- **Kill switch:** `settings.retrieval_paused` returns no chunks.

## Config (.env)
```
RAG_ENABLED=1
RAG_EMBEDDER=hash            # or minilm
RAG_VISION=mock             # openai for real GPT seller-photo descriptions
# RAG_VISION_MODEL=gpt-6-luna  # defaults to OPENAI_MODEL
RAG_MINILM_REVISION=<40-char commit of sentence-transformers/all-MiniLM-L6-v2>
RAG_MINILM_SHA256=<sha256 of that commit's model.safetensors>
```
Get both from the model's Hugging Face page (Files → commit history, and the LFS SHA256 shown on `model.safetensors`). Install `requirements-rag.txt` for MiniLM.

## Not done yet
- pgvector: embeddings are float32 `bytea`/BLOB and scored in numpy *after* the SQL scope filter. That's small per negotiation and works on SQLite tests and the local Windows Postgres (no pgvector build). Switch to a `vector(384)` column once we're on the `pgvector/pgvector` Docker image.
- Offline Ollama Qwen2.5-VL vision remains unimplemented. GPT mode supports real vision via the seller-owned `seller_images` upload path; the negotiating agent receives only C-29/C-32-screened facts.
- Admin endpoints for policies and for reviewing/releasing flagged chunks.
- The injection screen is pattern-based: it catches the obvious stuff (and our Karim scenario), not paraphrased attacks. The real guarantees still come from the price check and tool scoping.
