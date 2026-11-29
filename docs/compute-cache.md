# Compute cache (parent shared API)

`compute_cache.py` stores only reproducible intermediate **bytes**. Runtime: Python stdlib (3.9+). No Redis service, pip package, additional page, or global setting is introduced.

- `key(namespace, version, *input_bytes)`: SHA-256 of length-framed inputs. Include source hash, algorithm version, options and fixture identity. Use `canonical_json(config)` for deterministic configuration bytes.
- `Memory(max_entries=128)`: process-local bounded memory.
- `SQLite(path)`: shared on one host across processes; use a path under the existing ignored build/cache directory. Never commit the SQLite file.
- `Redis(client, prefix="compute-cache:v1")`: optional adapter for a caller-provided binary Redis-style `get`/`set(ex=...)` client; no redis-py dependency or server provisioned by this library.
- `get_or_compute(cache, key, callable, ttl=3600)`: returns `(bytes, cache_hit)`; pass `None` to bypass caching completely.

These do **not** replace the parent `vendor_sync.py`'s audit-scoped immutable Git snapshot cache. They do **not** store permanent assets (CaChereCyCle's job). In CI, worker machines have separate local disks, so caching across runners needs the already available Actions Cache with an immutable key. Redis may be evaluated **only after** measuring a repeated cross-process/network bottleneck; installing Redis or a Python Redis client solely to reduce test time is not justified by current measurements.

No auto-fallback occurs on backend errors: failures are surfaced, so callers must explicitly bypass an unavailable cache with `None` rather than silently reporting successful caching.

Cache only deterministic parse/build/transform results; do not cache test success/failure, exceptions, secrets, live permission decisions, moving Git refs, or changes to external world state. A cache hit never skips the assertions. Prefer plain recomputation for small or unique inputs.

Example:

```python
from compute_cache import SQLite, canonical_json, get_or_compute, key
blob = b"fixture bytes"
config = {"mode": "fast"}
cache_key = key("example-parse", "algorithm-v1", blob, canonical_json(config))
result, hit = get_or_compute(SQLite("build/cache/intermediates.sqlite3"),
                             cache_key, lambda: blob.upper())
assert result == blob.upper()  # assertion always runs
```

For a real rollout, capture 3 cold and 3 warm runs, hit/miss ratio, elapsed time, cache size, and setup cost. Keep the cache disabled when warm savings do not exceed setup/invalidation overhead.
