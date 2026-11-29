"""Deterministic compute cache (stdlib, Python 3.9+).

Ephemeral computed bytes only. Never cache test verdicts, credentials, mutable
Git refs or unverified remote responses. CaChereCyCle remains the canonical
store for permanent assets, not an execution cache.

Use a versioned namespace and content-based input keys; changing any
algorithm, config or input bytes must change the key. SQLite supports multiple
processes on one host. Memory is process-local. Redis is an optional backend
for a caller-supplied RESP-compatible connection; no redis-py dependency.
"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import threading
from contextlib import contextmanager
import time
from pathlib import Path
from typing import Callable


def key(namespace: str, version: str, *parts: bytes) -> str:
    """SHA-256 key of length-framed immutable bytes; no ambiguous concatenation."""
    if not isinstance(namespace, str) or not namespace or not isinstance(version, str) or not version:
        raise ValueError("namespace and version must be nonempty strings")
    labels = (namespace.encode("utf-8"), version.encode("utf-8"), *parts)
    if any(not isinstance(part, bytes) for part in labels):
        raise TypeError("key parts must be bytes (encode JSON/config canonically first)")
    digest = hashlib.sha256()
    for part in labels:
        digest.update(len(part).to_bytes(8, "big"))
        digest.update(part)
    return digest.hexdigest()


def canonical_json(value: object) -> bytes:
    """Stable JSON bytes for configuration; non-JSON values fail closed."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _validate(entry_key: str, value: bytes, ttl: float) -> None:
    if not isinstance(entry_key, str) or len(entry_key) != 64 or any(c not in "0123456789abcdef" for c in entry_key):
        raise ValueError("cache key must be a lowercase SHA-256 hex digest")
    if not isinstance(value, bytes):
        raise TypeError("cache values must be immutable bytes")
    if not isinstance(ttl, (int, float)) or isinstance(ttl, bool) or not 0 < ttl <= 86400 * 30:
        raise ValueError("ttl must be positive and at most 30 days")


class Memory:
    """Process-local byte cache, with bounded entries and lazy expiry."""

    def __init__(self, *, max_entries: int = 128) -> None:
        if not isinstance(max_entries, int) or isinstance(max_entries, bool) or max_entries < 1:
            raise ValueError("max_entries must be positive")
        self.max_entries = max_entries
        self._items: dict[str, tuple[float, bytes, str]] = {}
        self._lock = threading.Lock()

    def get(self, entry_key: str) -> bytes | None:
        with self._lock:
            row = self._items.get(entry_key)
            if row is None:
                return None
            expires, data, digest = row
            if expires <= time.time() or hashlib.sha256(data).hexdigest() != digest:
                self._items.pop(entry_key, None)
                return None
            return data

    def set(self, entry_key: str, value: bytes, ttl: float = 3600) -> None:
        _validate(entry_key, value, ttl)
        with self._lock:
            self._items.pop(entry_key, None)
            self._items[entry_key] = (time.time() + ttl, value, hashlib.sha256(value).hexdigest())
            while len(self._items) > self.max_entries:
                self._items.pop(next(iter(self._items)))


class SQLite:
    """Local durable cache; no migrations, network service, or external modules."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(self.path), timeout=10)
        try:
            con.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, value BLOB NOT NULL, sha256 TEXT NOT NULL, expires REAL NOT NULL)")
        except BaseException:
            con.close()
            raise
        return con

    @contextmanager
    def _session(self):
        con = self._connect()
        try:
            with con:
                yield con
        finally:
            con.close()

    def get(self, entry_key: str) -> bytes | None:
        with self._session() as con:
            row = con.execute("SELECT value, sha256, expires FROM cache WHERE key = ?", (entry_key,)).fetchone()
            if row is None:
                return None
            data, digest, expires = row
            if expires <= time.time() or hashlib.sha256(data).hexdigest() != digest:
                con.execute("DELETE FROM cache WHERE key = ?", (entry_key,))
                return None
            return data

    def set(self, entry_key: str, value: bytes, ttl: float = 3600) -> None:
        _validate(entry_key, value, ttl)
        with self._session() as con:
            con.execute("INSERT OR REPLACE INTO cache (key, value, sha256, expires) VALUES (?, ?, ?, ?)",
                        (entry_key, value, hashlib.sha256(value).hexdigest(), time.time() + ttl))


class Redis:
    """Optional adapter for a caller-supplied Redis-style binary client.

    The client must implement get(name) -> bytes|None and
    set(name, bytes, ex=seconds). The caller owns its connection lifecycle.
    No Redis server, redis-py installation or network access occurs at import.
    """

    def __init__(self, client, *, prefix: str = "compute-cache:v1") -> None:
        if not isinstance(prefix, str) or not prefix or any(ord(c) < 33 for c in prefix):
            raise ValueError("prefix must be nonempty and contain no whitespace")
        self.client = client
        self.prefix = prefix

    def _name(self, entry_key: str) -> str:
        if (not isinstance(entry_key, str) or len(entry_key) != 64
                or any(c not in "0123456789abcdef" for c in entry_key)):
            raise ValueError("cache key must be lowercase SHA-256 hex")
        return self.prefix + ":" + entry_key

    def get(self, entry_key: str) -> bytes | None:
        packed = self.client.get(self._name(entry_key))
        if packed is None:
            return None
        if not isinstance(packed, bytes) or len(packed) < 65 or packed[64:65] != b":":
            return None
        data = packed[65:]
        return data if hashlib.sha256(data).hexdigest().encode("ascii") == packed[:64] else None

    def set(self, entry_key: str, value: bytes, ttl: float = 3600) -> None:
        _validate(entry_key, value, ttl)
        packed = hashlib.sha256(value).hexdigest().encode("ascii") + b":" + value
        self.client.set(self._name(entry_key), packed, ex=math.ceil(ttl))


def get_or_compute(cache, entry_key: str, compute: Callable[[], bytes], *, ttl: float = 3600) -> tuple[bytes, bool]:
    """Return (bytes, hit); cache=None deliberately bypasses caching.

    Backend errors propagate rather than silently skip correctness checks.
    The compute callback is invoked only on a miss, never for cached verdicts.
    """
    if cache is None:
        return compute(), False
    existing = cache.get(entry_key)
    if existing is not None:
        return existing, True
    value = compute()
    cache.set(entry_key, value, ttl)
    return value, False
