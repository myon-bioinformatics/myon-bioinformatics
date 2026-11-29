"""Offline cache API contracts; no Redis server or network required."""
import hashlib
import tempfile
import time
import unittest
from pathlib import Path

from compute_cache import Memory, SQLite, canonical_json, get_or_compute, key


class ComputeCacheTests(unittest.TestCase):
    def test_canonical_key_and_domain_separation(self):
        self.assertEqual(canonical_json({"z": 1, "a": 2}), b'{"a":2,"z":1}')
        self.assertEqual(key("test", "1", b"a", b"bc"), key("test", "1", b"a", b"bc"))
        self.assertNotEqual(key("test", "1", b"a", b"bc"), key("test", "1", b"ab", b"c"))
        self.assertNotEqual(key("test", "1", b"abc"), key("test", "2", b"abc"))
        with self.assertRaises(TypeError):
            key("test", "1", "abc")

    def test_memory_hit_miss_and_expiry(self):
        cache = Memory()
        k = key("unit", "1", b"input")
        count = []
        def build():
            count.append(1)
            return b"result"
        self.assertEqual(get_or_compute(cache, k, build), (b"result", False))
        self.assertEqual(get_or_compute(cache, k, build), (b"result", True))
        self.assertEqual(len(count), 1)
        cache._items[k] = (time.time() - 1, b"result", hashlib.sha256(b"result").hexdigest())
        self.assertEqual(cache.get(k), None)
        self.assertEqual(get_or_compute(cache, k, build), (b"result", False))

    def test_sqlite_cross_instance_and_corruption(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cache.sqlite3"
            one, two = SQLite(path), SQLite(path)
            k = key("unit", "1", b"x")
            self.assertIsNone(one.get(k))
            one.set(k, b"result")
            self.assertEqual(two.get(k), b"result")
            with two._connect() as con:
                con.execute("UPDATE cache SET value = ? WHERE key = ?", (b"bad", k))
            self.assertIsNone(one.get(k))
            self.assertIsNone(two.get(k))

    def test_memory_eviction_and_types(self):
        cache = Memory(max_entries=1)
        a, b = key("n", "1", b"a"), key("n", "1", b"b")
        cache.set(a, b"a")
        cache.set(b, b"b")
        self.assertIsNone(cache.get(a))
        self.assertEqual(cache.get(b), b"b")
        with self.assertRaises(ValueError):
            cache.set(a, b"a", ttl=0)
        with self.assertRaises(TypeError):
            cache.set(a, "str")

    def test_compute_failure_not_cached(self):
        cache = Memory()
        k = key("unit", "1", b"f")
        def fail():
            raise RuntimeError("failed")
        with self.assertRaises(RuntimeError):
            get_or_compute(cache, k, fail)
        self.assertIsNone(cache.get(k))


if __name__ == "__main__":
    unittest.main()
