"""
Semantic Cache Engine - Core Module (v2.0)
Drop-in LLM response cache with ChromaDB vector backend AND zero-dependency
normalized character n-gram + token TF-IDF cosine similarity fallback.
"""
from __future__ import annotations

import functools
import hashlib
import math
import re
import sqlite3
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

try:
    import chromadb
except ImportError:
    chromadb = None

try:
    from sentence_transformers import SentenceTransformer
except ImportError:
    SentenceTransformer = None


_WORD_RE = re.compile(r"[a-z0-9]+")


def _lite_embed(text: str) -> dict[str, float]:
    """Compute a normalized sparse TF vector over tokens and character trigrams."""
    norm = " ".join(_WORD_RE.findall(text.lower()))
    if not norm:
        return {}
    features: Counter[str] = Counter()
    for word in norm.split():
        features[f"w:{word}"] += 2.0
    padded = f" {norm} "
    for i in range(max(0, len(padded) - 2)):
        features[f"c:{padded[i:i+3]}"] += 1.0
    magnitude = math.sqrt(sum(v * v for v in features.values()))
    if magnitude == 0:
        return {}
    return {k: v / magnitude for k, v in features.items()}


def _cosine_sparse(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    return sum(val * b.get(k, 0.0) for k, val in a.items())


class _LiteCollection:
    """Zero-ML-dependency semantic vector store with optional SQLite persistence."""

    def __init__(self, persist_dir: str | None = None, name: str = "llm_cache"):
        self.name = name
        self._persist_dir = persist_dir
        self._entries: dict[str, dict[str, Any]] = {}
        self._db: sqlite3.Connection | None = None
        if persist_dir:
            Path(persist_dir).mkdir(parents=True, exist_ok=True)
            db_path = Path(persist_dir) / f"{name}.sqlite3"
            self._db = sqlite3.connect(str(db_path))
            self._db.execute(
                """
                CREATE TABLE IF NOT EXISTS cache_entries (
                    id TEXT PRIMARY KEY,
                    response TEXT NOT NULL,
                    query TEXT NOT NULL,
                    cached_at REAL NOT NULL
                )
                """
            )
            self._db.commit()
            for row_id, response, query, cached_at in self._db.execute(
                "SELECT id, response, query, cached_at FROM cache_entries"
            ):
                self._entries[row_id] = {
                    "response": response,
                    "query": query,
                    "cached_at": cached_at,
                    "vec": _lite_embed(query),
                }

    def count(self) -> int:
        return len(self._entries)

    def upsert(self, doc_id: str, query: str, response: str, cached_at: float) -> None:
        self._entries[doc_id] = {
            "response": response,
            "query": query,
            "cached_at": cached_at,
            "vec": _lite_embed(query),
        }
        if self._db is not None:
            self._db.execute(
                """
                INSERT OR REPLACE INTO cache_entries (id, response, query, cached_at)
                VALUES (?, ?, ?, ?)
                """,
                (doc_id, response, query, cached_at),
            )
            self._db.commit()

    def query_best(self, query: str) -> tuple[str, str, float, float] | None:
        if not self._entries:
            return None
        q_vec = _lite_embed(query)
        best: tuple[str, str, float, float] | None = None
        for doc_id, item in self._entries.items():
            sim = _cosine_sparse(q_vec, item["vec"])
            if best is None or sim > best[2]:
                best = (doc_id, item["response"], sim, item["cached_at"])
        return best

    def evict_oldest(self) -> bool:
        if not self._entries:
            return False
        oldest_id = min(self._entries, key=lambda k: self._entries[k]["cached_at"])
        self.delete(oldest_id)
        return True

    def delete(self, doc_id: str) -> None:
        self._entries.pop(doc_id, None)
        if self._db is not None:
            self._db.execute("DELETE FROM cache_entries WHERE id = ?", (doc_id,))
            self._db.commit()

    def clear(self) -> None:
        self._entries.clear()
        if self._db is not None:
            self._db.execute("DELETE FROM cache_entries")
            self._db.commit()


class SemanticCache:
    """
    Semantic similarity cache for LLM responses.

    Uses ChromaDB + sentence-transformers when `backend="chroma"` (or when
    installed with `backend="auto"` and a heavy embedder is desired), and
    falls back cleanly to a zero-dependency SQLite/in-memory TF-IDF cosine engine.
    """

    def __init__(
        self,
        collection_name: str = "llm_cache",
        similarity_threshold: float = 0.85,
        max_entries: int = 10000,
        ttl_seconds: int = 3600,
        persist_dir: str | None = None,
        embedding_model: str = "all-mpnet-base-v2",
        ttl: int | None = None,
        persist_directory: str | None = None,
        backend: str = "auto",
    ):
        if ttl is not None:
            ttl_seconds = ttl
        if persist_directory is not None:
            persist_dir = persist_directory

        self.similarity_threshold = similarity_threshold
        self.max_entries = max_entries
        self.ttl_seconds = ttl_seconds
        self.stats = {"hits": 0, "misses": 0, "evictions": 0}
        self._collection_name = collection_name

        use_chroma = backend == "chroma" or (
            backend == "auto" and chromadb is not None and SentenceTransformer is not None
        )
        if use_chroma:
            if chromadb is None or SentenceTransformer is None:
                raise ImportError("pip install chromadb sentence-transformers")
            self._backend = "chroma"
            self._model = SentenceTransformer(embedding_model)
            self._client = (
                chromadb.PersistentClient(path=persist_dir)
                if persist_dir
                else chromadb.Client()
            )
            self._collection = self._client.get_or_create_collection(
                name=collection_name,
                metadata={"hnsw:space": "cosine"},
            )
        else:
            self._backend = "lite"
            self._lite = _LiteCollection(persist_dir=persist_dir, name=collection_name)

    def _entry_count(self) -> int:
        if self._backend == "chroma":
            return self._collection.count()
        return self._lite.count()

    def get(self, query: str) -> str | None:
        """Return cached response if similarity >= threshold and TTL has not expired."""
        if self._entry_count() == 0:
            self.stats["misses"] += 1
            return None

        if self._backend == "lite":
            match = self._lite.query_best(query)
            if match is None:
                self.stats["misses"] += 1
                return None
            doc_id, response, similarity, cached_at = match
            if similarity < self.similarity_threshold:
                self.stats["misses"] += 1
                return None
            if time.time() - cached_at > self.ttl_seconds:
                self._lite.delete(doc_id)
                self.stats["misses"] += 1
                return None
            self.stats["hits"] += 1
            return response

        embedding = self._model.encode(query).tolist()
        results = self._collection.query(
            query_embeddings=[embedding],
            n_results=1,
            include=["documents", "metadatas", "distances"],
        )
        if not results["documents"][0]:
            self.stats["misses"] += 1
            return None

        distance = results["distances"][0][0]
        similarity = 1.0 - distance
        if similarity >= self.similarity_threshold:
            metadata = results["metadatas"][0][0]
            if time.time() - metadata.get("cached_at", 0) > self.ttl_seconds:
                self.stats["misses"] += 1
                return None
            self.stats["hits"] += 1
            return results["documents"][0][0]

        self.stats["misses"] += 1
        return None

    def put(self, query: str, response: str) -> None:
        """Store a query-response pair, evicting the oldest entry if full."""
        if self._entry_count() >= self.max_entries:
            self._evict_oldest()

        doc_id = hashlib.sha256(query.encode("utf-8")).hexdigest()
        now = time.time()

        if self._backend == "lite":
            self._lite.upsert(doc_id, query[:1000], response, now)
            return

        embedding = self._model.encode(query).tolist()
        self._collection.upsert(
            ids=[doc_id],
            embeddings=[embedding],
            documents=[response],
            metadatas=[
                {
                    "query": query[:500],
                    "cached_at": now,
                    "query_length": len(query),
                    "response_length": len(response),
                }
            ],
        )

    def _evict_oldest(self) -> None:
        if self._backend == "lite":
            if self._lite.evict_oldest():
                self.stats["evictions"] += 1
            return

        all_data = self._collection.get(include=["metadatas"])
        if all_data["ids"]:
            oldest_id = min(
                zip(all_data["ids"], all_data["metadatas"]),
                key=lambda x: x[1].get("cached_at", 0),
            )[0]
            self._collection.delete(ids=[oldest_id])
            self.stats["evictions"] += 1

    @property
    def hit_rate(self) -> float:
        total = self.stats["hits"] + self.stats["misses"]
        if total == 0:
            return 0.0
        return (self.stats["hits"] / total) * 100.0

    def clear(self) -> None:
        if self._backend == "lite":
            self._lite.clear()
        else:
            self._client.delete_collection(self._collection.name)
            self._collection = self._client.get_or_create_collection(
                name=self._collection.name,
                metadata={"hnsw:space": "cosine"},
            )
        self.stats = {"hits": 0, "misses": 0, "evictions": 0}

    def wrap(self, func: Callable[..., str]) -> Callable[..., str]:
        @functools.wraps(func)
        def wrapper(query: str, *args: Any, **kwargs: Any) -> str:
            cached = self.get(query)
            if cached is not None:
                return cached
            response = func(query, *args, **kwargs)
            self.put(query, response)
            return response

        return wrapper

    def __repr__(self) -> str:
        return (
            f"SemanticCache(backend={self._backend}, entries={self._entry_count()}, "
            f"hit_rate={self.hit_rate:.1f}%, threshold={self.similarity_threshold})"
        )


def cache_wrap(cache_instance: SemanticCache) -> Callable[..., Any]:
    """Decorator for caching single-prompt LLM functions."""

    def decorator(func: Callable[..., str]) -> Callable[..., str]:
        @functools.wraps(func)
        def wrapper(query: str, *args: Any, **kwargs: Any) -> str:
            cached = cache_instance.get(query)
            if cached is not None:
                return cached
            response = func(query, *args, **kwargs)
            cache_instance.put(query, response)
            return response

        return wrapper

    return decorator
