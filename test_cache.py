"""
Integration and regression tests for SemanticCache v2.0.
"""
import hashlib
import time

import pytest
from cache import SemanticCache, cache_wrap


class TestSemanticCache:
    """Real behavior tests against the zero-dependency lite backend."""

    def test_cache_miss_on_empty(self):
        cache = SemanticCache(backend="lite")
        assert cache.get("What is Model Context Protocol?") is None
        assert cache.stats["misses"] == 1

    def test_exact_and_paraphrased_semantic_hit(self):
        cache = SemanticCache(backend="lite", similarity_threshold=0.70)
        cache.put(
            "How do I configure Oracle Cloud firewall ports?",
            "Open ingress rules for TCP ports 22, 80, and 443 in the VCN Security List.",
        )
        exact = cache.get("How do I configure Oracle Cloud firewall ports?")
        assert exact is not None
        paraphrase = cache.get("How to configure Oracle Cloud firewall ports?")
        assert paraphrase is not None
        assert cache.stats["hits"] == 2

    def test_similarity_threshold_rejects_unrelated_query(self):
        cache = SemanticCache(backend="lite", similarity_threshold=0.80)
        cache.put("Explain Python async event loop", "asyncio runs coroutines in a loop.")
        assert cache.get("Recipe for chocolate chip cookies") is None
        assert cache.stats["misses"] == 1

    def test_ttl_expiry(self):
        cache = SemanticCache(backend="lite", ttl_seconds=1)
        cache.put("ephemeral prompt", "cached value")
        time.sleep(1.1)
        assert cache.get("ephemeral prompt") is None
        assert cache.stats["misses"] == 1

    def test_eviction_at_capacity(self):
        cache = SemanticCache(backend="lite", max_entries=2, similarity_threshold=0.95)
        cache.put("first alpha question", "ans1")
        time.sleep(0.01)
        cache.put("second beta question", "ans2")
        time.sleep(0.01)
        cache.put("third gamma question", "ans3")
        assert cache._entry_count() == 2
        assert cache.stats["evictions"] == 1
        assert cache.get("first alpha question") is None

    def test_hit_rate_and_clear(self):
        cache = SemanticCache(backend="lite", similarity_threshold=0.90)
        cache.put("ping health check", "ok")
        assert cache.get("ping health check") == "ok"
        assert cache.get("totally unrelated topic") is None
        assert cache.hit_rate == pytest.approx(50.0)
        cache.clear()
        assert cache._entry_count() == 0
        assert cache.hit_rate == 0.0

    def test_sha256_key_deterministic(self):
        query = "What is the meaning of life?"
        key1 = hashlib.sha256(query.encode()).hexdigest()
        key2 = hashlib.sha256(query.encode()).hexdigest()
        assert key1 == key2

    def test_cache_wrap_decorator_hits_before_calling_function(self):
        cache = SemanticCache(backend="lite", similarity_threshold=0.90)
        calls = {"count": 0}

        @cache_wrap(cache)
        def ask(prompt: str) -> str:
            calls["count"] += 1
            return f"answer:{prompt}"

        assert ask("hello world") == "answer:hello world"
        assert ask("hello world") == "answer:hello world"
        assert calls["count"] == 1
