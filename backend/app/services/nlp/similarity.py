"""Text embeddings for duplicate detection and issue clustering.

`SentenceTransformerEmbedder` is used when the optional `sentence-transformers` package is
installed. Otherwise `HashingEmbedder` provides a deterministic, dependency-free
fallback (hashed word unigrams/bigrams + character trigrams, L2-normalised). Thresholds
are calibrated per backend because their similarity distributions differ.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from functools import lru_cache
from typing import Protocol

log = logging.getLogger(__name__)

_STOP = frozenset(
    "a an the and or but if then of to in on at for with from by is are was were be been it this that these those i my me we our you your "
    "has have had do does did not no so as just after before when while also any some can could would should will".split()
)
_TOKEN = re.compile(r"[a-z0-9][a-z0-9.+_-]*")


class Embedder(Protocol):
    name: str
    duplicate_threshold: float
    cluster_threshold: float

    def encode(self, texts: list[str]) -> list[list[float]]: ...


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def normalize_text(text: str) -> str:
    text = re.sub(r"https?://\S+", " ", text.lower())
    text = re.sub(r"[^a-z0-9.+_\- ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


class HashingEmbedder:
    name = "hashing-v1"
    duplicate_threshold = 0.86
    cluster_threshold = 0.42

    def __init__(self, dim: int = 1024):
        self.dim = dim

    def _features(self, text: str) -> dict[int, float]:
        words = [w.strip(".-_") for w in _TOKEN.findall(normalize_text(text))]
        words = [w for w in words if w and w not in _STOP]
        feats: dict[int, float] = {}

        def add(token: str, weight: float) -> None:
            h = int.from_bytes(hashlib.blake2b(token.encode(), digest_size=8).digest(), "big")
            idx = h % self.dim
            sign = 1.0 if (h >> 63) & 1 else -1.0
            feats[idx] = feats.get(idx, 0.0) + sign * weight

        for w in words:
            add("w:" + w, 1.0)
        for a, b in zip(words, words[1:], strict=False):
            add(f"b:{a}_{b}", 0.7)
        joined = " ".join(words)
        for i in range(len(joined) - 2):
            add("c:" + joined[i : i + 3], 0.15)
        return feats

    def encode(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            vec = [0.0] * self.dim
            for i, v in self._features(t).items():
                vec[i] = v
            norm = math.sqrt(sum(x * x for x in vec)) or 1.0
            out.append([round(x / norm, 6) for x in vec])
        return out


class SentenceTransformerEmbedder:
    duplicate_threshold = 0.93
    cluster_threshold = 0.68

    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer  # optional dependency

        self.model = SentenceTransformer(model_name)
        self.name = f"st:{model_name.split('/')[-1]}"

    def encode(self, texts: list[str]) -> list[list[float]]:
        vecs = self.model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return [[round(float(x), 6) for x in v] for v in vecs]


@lru_cache(maxsize=4)
def get_embedder(backend: str = "auto", model_name: str = "sentence-transformers/all-MiniLM-L6-v2") -> Embedder:
    if backend in ("auto", "sentence-transformers"):
        try:
            emb = SentenceTransformerEmbedder(model_name)
            log.info("Using sentence-transformers embedder %s", model_name)
            return emb
        except Exception as exc:  # ImportError, model download failure, ...
            if backend == "sentence-transformers":
                raise
            log.info("sentence-transformers unavailable (%s); using hashing embedder", exc.__class__.__name__)
    return HashingEmbedder()
