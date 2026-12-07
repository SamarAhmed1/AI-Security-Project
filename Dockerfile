# Backend API (FastAPI). Build from the repo root:  docker compose build backend
# Digest pin: run scripts/pin_images.py on a machine with Docker.
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
RUN useradd --create-home --uid 10001 app
WORKDIR /app
# Hash-locked installs (R11, Part B3): every package and every transitive dependency is pinned to
# an exact version and SHA-256. pip refuses anything that doesn't match. Regenerate the locks from
# requirements.txt / requirements-rag.txt with the commands in docs/dependencies.md.
COPY requirements.lock requirements-rag.lock ./
# INSTALL_RAG_MODEL=true adds sentence-transformers/torch (several GB with CUDA) for RAG_EMBEDDER=minilm.
ARG INSTALL_RAG_MODEL=false
RUN if [ "$INSTALL_RAG_MODEL" = "true" ]; then \
      pip install --no-cache-dir --timeout 60 --retries 10 --require-hashes --only-binary=:all: -r requirements-rag.lock; \
    else \
      pip install --no-cache-dir --timeout 60 --retries 10 --require-hashes --only-binary=:all: -r requirements.lock; \
    fi
COPY alembic.ini ./
COPY migrations migrations
COPY app app
COPY digital_bazaar_harness/openai_client.py digital_bazaar_harness/openai_client.py
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
