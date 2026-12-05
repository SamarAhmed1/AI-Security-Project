# Backend API (FastAPI). Build from the repo root:  docker compose build backend
# TODO(platform, SC-xx): pin the base image by digest.
FROM python:3.13-slim
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY requirements.txt requirements-rag.txt ./
# INSTALL_RAG_MODEL=true adds sentence-transformers/torch (~1-2 GB) for RAG_EMBEDDER=minilm.
ARG INSTALL_RAG_MODEL=false
RUN pip install --no-cache-dir --timeout 60 --retries 10 -r requirements.txt \
 && if [ "$INSTALL_RAG_MODEL" = "true" ]; then pip install --no-cache-dir --timeout 60 --retries 10 -r requirements-rag.txt; fi
COPY alembic.ini ./
COPY migrations migrations
COPY app app
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
