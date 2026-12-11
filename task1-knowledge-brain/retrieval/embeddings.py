from __future__ import annotations

import hashlib
import math
import re
from functools import lru_cache
import numpy as np


TOKEN_RE = re.compile(r"[a-z0-9]+")


class LocalEmbedder:
    """Uses fastembed BAAI/bge-small-en-v1.5 when enabled; uses fast deterministic hashed-ngram vectors offline."""

    def __init__(self, fallback_dim: int = 384) -> None:
        self._fallback_dim = fallback_dim
        self._model = None
        self._backend = "hashed-ngram"
        import os

        if os.getenv("USE_FASTEMBED", "false").lower() == "true":
            try:
                from fastembed import TextEmbedding

                local_only = os.getenv("ALLOW_EMBEDDING_DOWNLOAD", "false").lower() != "true"
                self._model = TextEmbedding(
                    model_name="BAAI/bge-small-en-v1.5",
                    local_files_only=local_only,
                )
                self._backend = "fastembed:BAAI/bge-small-en-v1.5"
            except Exception:
                self._model = None

    @property
    def backend_name(self) -> str:
        return self._backend

    def _hash_embed(self, text: str) -> np.ndarray:
        vec = np.zeros(self._fallback_dim, dtype=np.float32)
        tokens = TOKEN_RE.findall(text.lower())
        if not tokens:
            return vec
        # Unigrams + bigrams for reasonable lexical similarity fallback
        features = list(tokens) + [f"{tokens[i]}_{tokens[i+1]}" for i in range(len(tokens) - 1)]
        for feat in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            val = int.from_bytes(digest, "little")
            idx = val % self._fallback_dim
            sign = 1.0 if ((val >> 16) & 1) else -1.0
            vec[idx] += sign
        norm = float(np.linalg.norm(vec))
        if norm > 0 and not math.isnan(norm):
            vec /= norm
        return vec

    def embed_texts(self, texts: list[str]) -> list[np.ndarray]:
        if not texts:
            return []
        if self._model is not None:
            try:
                vecs = [np.asarray(v, dtype=np.float32) for v in self._model.embed(texts)]
                normalized: list[np.ndarray] = []
                for v in vecs:
                    n = float(np.linalg.norm(v))
                    normalized.append(v / n if n > 0 else v)
                return normalized
            except Exception:
                # Fall back smoothly if runtime model inference fails
                pass
        return [self._hash_embed(t) for t in texts]

    def embed_query(self, query: str) -> np.ndarray:
        return self.embed_texts([query])[0]


@lru_cache(maxsize=1)
def get_embedder() -> LocalEmbedder:
    return LocalEmbedder()


def to_blob(vec: np.ndarray) -> bytes:
    return vec.astype(np.float32).tobytes()


def from_blob(blob: bytes, dim: int) -> np.ndarray:
    arr = np.frombuffer(blob, dtype=np.float32)
    if dim and len(arr) != dim:
        return np.zeros(dim, dtype=np.float32)
    return arr
