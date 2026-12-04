"""Embedders. `HashEmbedder` is offline and deterministic (tests, dev without the
model). `MiniLMEmbedder` loads all-MiniLM-L6-v2 from a pinned commit, accepts
safetensors only and checks the weights' SHA-256 before loading (M1 §2.5)."""
import hashlib
import os
import re
from pathlib import Path

import numpy as np

DIM = 384
_TOKEN = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")


def to_bytes(vector) -> bytes:
    return np.asarray(vector, dtype='<f4').tobytes()


def from_bytes(blob: bytes):
    return np.frombuffer(blob, dtype='<f4')


class HashEmbedder:
    """Feature-hashed unigrams + bigrams. Lexical, but stable and dependency-free."""
    name = 'hash-v1-384'
    min_score = 0.08

    def embed(self, texts):
        out = np.zeros((len(texts), DIM), dtype=np.float32)
        for row, text in enumerate(texts):
            tokens = _TOKEN.findall(text.lower())
            for feature in tokens + [a + ' ' + b for a, b in zip(tokens, tokens[1:])]:
                digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
                index = int.from_bytes(digest[:4], 'little') % DIM
                out[row, index] += 1.0 if digest[4] & 1 else -1.0
            norm = np.linalg.norm(out[row])
            if norm:
                out[row] /= norm
        return out


class MiniLMEmbedder:
    REPO = 'sentence-transformers/all-MiniLM-L6-v2'
    WEIGHTS = 'model.safetensors'
    min_score = 0.25

    def __init__(self, revision: str, weights_sha256: str, cache_dir: str | None = None):
        if not re.fullmatch(r'[0-9a-f]{40}', revision or ''):
            raise RuntimeError('RAG_MINILM_REVISION must be a full 40-char commit hash, not a branch or tag.')
        if not re.fullmatch(r'[0-9a-f]{64}', weights_sha256 or ''):
            raise RuntimeError('RAG_MINILM_SHA256 must be the SHA-256 of model.safetensors.')
        from huggingface_hub import snapshot_download
        from sentence_transformers import SentenceTransformer

        path = Path(snapshot_download(
            self.REPO, revision=revision, cache_dir=cache_dir,
            # Never fetch pickle-based weights (.bin/.pt); config/tokenizer files only otherwise.
            allow_patterns=['*.json', '*.txt', 'model.safetensors', '1_Pooling/*'],
        ))
        if any(path.rglob('*.bin')) or any(path.rglob('*.pt')) or any(path.rglob('*.pkl')):
            raise RuntimeError('Pickle-format weights present in model snapshot; refusing to load.')
        actual = hashlib.sha256((path / self.WEIGHTS).read_bytes()).hexdigest()
        if actual != weights_sha256:
            raise RuntimeError(f'Embedding weights hash mismatch (got {actual}); refusing to load.')
        self.model = SentenceTransformer(str(path), device='cpu', local_files_only=True)
        self.name = f'{self.REPO}@{revision[:12]}'

    def embed(self, texts):
        return np.asarray(self.model.encode(list(texts), normalize_embeddings=True), dtype=np.float32)


def from_env():
    kind = os.getenv('RAG_EMBEDDER', 'hash')
    if kind == 'hash':
        return HashEmbedder()
    if kind == 'minilm':
        return MiniLMEmbedder(os.getenv('RAG_MINILM_REVISION', ''), os.getenv('RAG_MINILM_SHA256', ''),
                              os.getenv('RAG_MODEL_CACHE'))
    raise RuntimeError(f'Unknown RAG_EMBEDDER {kind!r}')
