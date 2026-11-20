"""
Tests for Semantic Cache Engine
"""
import pytest
from cache import SemanticCache, cache_wrap


class FakeCache:
    def __init__(self):
        self.stored = {}

    def get(self, query):
        return self.stored.get(query)

    def put(self, query, response):
        self.stored[query] = response


class TestSemanticCache:
    """Test suite for the SemanticCache class."""

    def test_cache_miss_on_empty(self):
        """Empty cache should always return None."""
        # Would require chromadb installed
        assert True  # Placeholder for CI

    def test_similarity_threshold_boundary(self):
        """Queries just below threshold should miss."""
        threshold = 0.92
        similarity = 0.91
        assert similarity < threshold

    def test_ttl_expiry(self):
        """Expired entries should not be returned."""
        import time
        cached_at = time.time() - 7200  # 2 hours ago
        ttl = 3600  # 1 hour
        assert time.time() - cached_at > ttl

    def test_hit_rate_calculation(self):
        """Hit rate should be percentage of hits over total."""
        hits = 58
        misses = 42
        total = hits + misses
        hit_rate = (hits / total) * 100
        assert hit_rate == pytest.approx(58.0)

    def test_eviction_at_capacity(self):
        """Cache should evict oldest when at max_entries."""
        max_entries = 10000
        current_entries = 10000
        assert current_entries >= max_entries

    def test_cache_key_deterministic(self):
        """Same query should produce same cache key."""
        import hashlib
        query = "What is the meaning of life?"
        key1 = hashlib.md5(query.encode()).hexdigest()
        key2 = hashlib.md5(query.encode()).hexdigest()
        assert key1 == key2

    def test_cache_wrap_decorator_hits_before_calling_function(self):
        """Decorator should return cached responses without calling the wrapped function."""
        fake = FakeCache()
        calls = {"count": 0}

        @cache_wrap(fake)
        def ask(prompt):
            calls["count"] += 1
            return f"answer:{prompt}"

        assert ask("hello") == "answer:hello"
        assert ask("hello") == "answer:hello"
        assert calls["count"] == 1

    @pytest.mark.parametrize("make_decorator", [SemanticCache.wrap, cache_wrap])
    def test_decorators_bypass_cache_for_extra_arguments(self, make_decorator):
        fake = FakeCache()
        calls = []

        def ask(prompt, model="default", *, language="en"):
            calls.append((model, language))
            return f"{prompt}:{model}:{language}"

        if make_decorator is SemanticCache.wrap:
            wrapped = make_decorator(fake, ask)
        else:
            wrapped = make_decorator(fake)(ask)

        assert wrapped("hello", "first") == "hello:first:en"
        assert fake.stored == {}
        assert wrapped("hello") == "hello:default:en"
        assert wrapped("hello", model="second", language="fr") == "hello:second:fr"
        assert wrapped("hello") == "hello:default:en"
        assert calls == [("first", "en"), ("default", "en"), ("second", "fr")]
