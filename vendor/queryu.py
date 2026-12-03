"""QueRyu — 再現できる取得が、確かな理解をつくる。

  Cache         : 生のページを gzip で保存し、取得ごとの来歴を manifest.jsonl に追記する
  PoliteFetcher : 取得元への負荷を抑えて取りに行く（キャッシュ優先・条件付きGET・間隔・直列）
  build()       : 取得元（BlueProbe の source）のページを集め、観測データセット(JSONL)を作る

同じファイルの道具（標準ライブラリのみ。Python からは queryu.<tool>.…(…)）:
  📥 python queryu.py --source NAME --years Y [--cache DIR] …     取得と観測データセット
  🗃️ python queryu.py share --cache DIR query|export|verify|import  キャッシュの検索・共有・照合（--spell でじゅもんにも）
  📦 python queryu.py archive pack|list|get                    汎用tarの作成・一覧・部分取得
  😀 python queryu.py emoji --lookup TEXT [--names FILE] …          絵文字の名前（任意の queryulib.emoji が必要）
  🧹 python queryu.py post -i EXTRACTED.json [--sort …] [--filter …]  抽出結果の並べ替え・絞り込み
検証付きキャッシュと汎用tar APIもこの queryu.py に含む（stdlib-only、追加ファイルなし）。

来歴（manifest.jsonl の1行）:
  key, url, group, status, file, sha256, bytes, fetched_at, last_modified, etag, code_version
  304（更新なし）や 404（ページなし）も1行として残す。「確認した」こと自体が記録になる。

データセットは data/observations/<source>/<entity>.jsonl に置き、隣に .manifest.json を置く。
生のスコアを含むので data/ は git に入れない。
"""

from __future__ import annotations

import argparse, asyncio, base64, datetime as dt, email.message, fnmatch, gzip, hashlib, importlib.util, io, json, math, os, re, subprocess, sys, tarfile, threading, time, unicodedata, urllib.error, urllib.parse, urllib.request, zlib
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import SimpleNamespace
from typing import Any

UA = "Aoi-QueRyu/0.1 (+https://github.com/myon-bioinformatics/Aoi; personal research)"


def code_version() -> str | None:
    """このコードの版（git のコミット）。測れなければ None（推測で埋めない）。"""
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                             cwd=Path(__file__).resolve().parent, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


if __name__ == "__main__":
    # runpy does not add the script directory; keep the existing CLI path contract.
    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here))

# Canonical source: offline verified cache and ordinary tar are part of queryu.py.
# CCCC's vendored cacherecycle.py remains an independently pinned spell codec.
import copy, stat, tempfile
from contextlib import contextmanager, nullcontext

class CacheIntegrityError(ValueError):
    """A cached body cannot be verified against its recorded acquisition."""


class _Cache:
    def __init__(self, root: Path, *, source_version: str | None = None):
        self.source_version = source_version
        self.root = Path(root)
        self.manifest = self.root / "manifest.jsonl"

    def _version(self) -> str | None:
        return self.source_version

    def _now(self) -> str:
        return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")

    def latest(self) -> dict[str, dict]:
        """ページごとの最新の来歴。本文を持つ取得（200/404）だけを対象にする。"""
        out = {}
        if self.manifest.exists():
            for line in self.manifest.read_text(encoding="utf-8").splitlines():
                e = json.loads(line)
                if e["status"] in (200, 404):
                    out[e["key"]] = e
        return out

    def _body_path(self, file: str) -> Path:
        """Resolve only relative paths that stay inside this cache root."""
        if not isinstance(file, str) or not file or "\\" in file or "\x00" in file:
            raise CacheIntegrityError("cache file must be a safe relative path")
        relative = Path(file)
        if relative.is_absolute() or ".." in relative.parts or ":" in file:
            raise CacheIntegrityError("cache file must be a safe relative path")
        try:
            root = self.root.resolve()
            path = (root / relative).resolve()
            path.relative_to(root)
        except (OSError, RuntimeError, ValueError) as exc:
            raise CacheIntegrityError("cache file escapes the cache root or cannot be resolved") from exc
        if path == root:
            raise CacheIntegrityError("cache file must name a body inside the cache root")
        # Preserve the final directory entry for no-overwrite publication: a
        # dangling symlink must count as an existing (invalid) blob, not be repaired.
        return root / relative

    def body_bytes(self, entry: dict) -> bytes:
        """Verify recorded metadata against decompressed bytes before decoding."""
        digest = entry.get("sha256")
        size = entry.get("bytes")
        if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
            raise CacheIntegrityError("cache entry requires sha256 as 64 lowercase hexadecimal characters")
        if type(size) is not int or size < 0:
            raise CacheIntegrityError("cache entry requires bytes as a nonnegative integer")
        path = self._body_path(entry.get("file"))
        try:
            content = gzip.decompress(path.read_bytes())
        except (OSError, EOFError, zlib.error) as exc:
            raise CacheIntegrityError(f"cannot read cached gzip body: {entry.get('file')!r}") from exc
        if len(content) != size:
            raise CacheIntegrityError(f"cache body bytes mismatch: recorded {size}, found {len(content)}")
        if hashlib.sha256(content).hexdigest() != digest:
            raise CacheIntegrityError("cache body sha256 mismatch")
        return content

    def body(self, entry: dict) -> str:
        return self.body_bytes(entry).decode("utf-8", errors="strict")

    def snapshot(self, entry: dict) -> dict:
        """Export verified HTML evidence only; bytes use body_bytes() and the receipt."""
        if entry.get("format") == "binary":
            raise CacheIntegrityError("binary assets have no HTML snapshot; use body_bytes")
        provenance = copy.deepcopy(entry)
        content = self.body_bytes(provenance)
        html = content.decode("utf-8", errors="strict")
        return {
            "schema": "html-snapshot/1", "html": html,
            "url": provenance.get("url"), "fetched_at": provenance.get("fetched_at"),
            "response_sha256": hashlib.sha256(content).hexdigest(),
            "content_sha256": hashlib.sha256(html.encode("utf-8")).hexdigest(),
            "encoding": "utf-8", "cache_entry": provenance,
        }

    def record(self, entry: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with self.manifest.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def put_bytes(self, key: str, url: str, group: str, status: int,
                  content: bytes, headers, *, media_type: str = "application/octet-stream") -> dict:
        """Store arbitrary raw bytes in the existing verified content-addressed cache.

        The *.bin.gz namespace differs from legacy *.html.gz. Never decode or
        normalize the original payload, and keep every acquisition receipt.
        """
        if type(content) is not bytes:
            raise TypeError("binary content must be bytes")
        if (not isinstance(media_type, str) or
                re.fullmatch(r"[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+", media_type) is None):
            raise ValueError("media_type must be a concrete MIME type without parameters")
        return self.put(key, url, group, status, content, headers, media_type=media_type)

    def put(self, key: str, url: str, group: str, status: int, content: bytes,
            headers, *, media_type: str | None = None) -> dict:
        digest = hashlib.sha256(content).hexdigest()
        file = f"blobs/{digest}.{'bin' if media_type is not None else 'html'}.gz"
        self.root.mkdir(parents=True, exist_ok=True)
        path = self._body_path(file)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Publish a fully written gzip atomically, never replacing an existing blob.
        # If another acquisition wins the race, verify its bytes instead of repairing it.
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".blob-", delete=False) as f:
                temporary = Path(f.name)
                f.write(gzip.compress(content, mtime=0))
                f.flush()
                os.fsync(f.fileno())
            try:
                os.link(temporary, path)
            except FileExistsError:
                pass
            verified = self.body_bytes({"file": file, "sha256": digest, "bytes": len(content)})
            if verified != content:
                raise CacheIntegrityError("cache blob content differs despite matching hash and length")
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        entry = {
            "key": key, "url": url, "group": group, "status": status, "file": file,
            "sha256": digest, "bytes": len(content), "fetched_at": self._now(),
            "last_modified": headers.get("last-modified"), "etag": headers.get("etag"),
            "code_version": self._version(),
        }
        if media_type is not None:
            entry["format"] = "binary"
            entry["media_type"] = media_type
        self.record(entry)
        return entry

_TEMP_CHUNK = 64 << 10


def _temporary_stream(spool_limit, directory):
    if spool_limit == 0:
        return tempfile.TemporaryFile(mode="w+b", dir=directory)
    return tempfile.SpooledTemporaryFile(max_size=spool_limit, mode="w+b", dir=directory)


class _TemporaryCompressed:
    """A context-owned zlib stream; seal before reading, verify before exposing bytes."""

    def __init__(self, stream, spool_limit, directory, max_bytes, level):
        self._stream = stream
        self._spool_limit, self._directory = spool_limit, directory
        self._max_bytes = max_bytes
        self._encoder = zlib.compressobj(level)
        self._hash = hashlib.sha256()
        self._size = 0
        self._sealed = self._failed = False

    def _check(self):
        if self._stream.closed or self._failed:
            raise ValueError("temporary compressed cache is closed or failed")

    def write(self, data):
        self._check()
        if self._sealed:
            raise ValueError("temporary compressed cache is sealed")
        view = memoryview(data).cast("B")
        if self._max_bytes is not None and self._size + len(view) > self._max_bytes:
            self._failed = True
            raise ValueError("temporary cache exceeds max_bytes")
        try:
            for offset in range(0, len(view), _TEMP_CHUNK):
                chunk = view[offset:offset + _TEMP_CHUNK]
                self._stream.write(self._encoder.compress(chunk))
                self._hash.update(chunk)
            self._size += len(view)
        except BaseException:
            self._failed = True
            raise
        return len(view)

    def _seal(self):
        self._check()
        if not self._sealed:
            try:
                self._stream.write(self._encoder.flush())
                self._compressed_size = self._stream.tell()
                self._encoder = None
                self._sealed = True
            except BaseException:
                self._failed = True
                raise

    @property
    def size(self):
        self._seal()
        return self._size

    @property
    def sha256(self):
        self._seal()
        return self._hash.hexdigest()

    @property
    def compressed_size(self):
        self._seal()
        return self._compressed_size

    @contextmanager
    def restore(self):
        """Yield a seekable verified stream; no bytes are exposed on corruption."""
        self._seal()
        self._stream.seek(0)
        decoder = zlib.decompressobj()
        digest = hashlib.sha256()
        size = 0
        with _temporary_stream(self._spool_limit, self._directory) as restored:
            try:
                while block := self._stream.read(_TEMP_CHUNK):
                    while block:
                        if decoder.eof:
                            raise CacheIntegrityError("temporary cache has trailing data")
                        data = decoder.decompress(block, min(_TEMP_CHUNK, self._size - size + 1))
                        size += len(data)
                        if size > self._size or decoder.unused_data:
                            raise CacheIntegrityError("temporary cache exceeds size or has trailing data")
                        digest.update(data)
                        restored.write(data)
                        block = decoder.unconsumed_tail
            except zlib.error as exc:
                raise CacheIntegrityError("invalid temporary compressed cache") from exc
            if not decoder.eof or size != self._size or digest.digest() != self._hash.digest():
                raise CacheIntegrityError("temporary cache is truncated or does not match its SHA-256")
            restored.seek(0)
            yield restored

    def spell(self, kinds=4096):
        """Use CCCC's byte-oriented API; only this opt-in path materializes compressed bytes."""
        self._seal()
        self._stream.seek(0)
        return _spell().spell(self._stream.read(), kinds)


@contextmanager
def temporary_compressed(*, spool_limit=8 << 20, max_bytes=None, level=6, directory=None):
    """Write bytes as they arrive; keep small streams in RAM, spill larger ones to disk.

    spool_limit=0 always uses a disk-backed TemporaryFile. Both the compressed
    stream and each verified restore are closed on exit (including exceptions).
    Accessing metadata, restore() or spell() seals the writer; no further writes.
    Sequential use only; CCCC spell conversion still needs the compressed bytes.
    """
    if type(spool_limit) is not int or spool_limit < 0:
        raise ValueError("spool_limit must be a nonnegative integer")
    if max_bytes is not None and (type(max_bytes) is not int or max_bytes < 0):
        raise ValueError("max_bytes must be a nonnegative integer or None")
    with _temporary_stream(spool_limit, directory) as stream:
        yield _TemporaryCompressed(stream, spool_limit, directory, max_bytes, level)


_CHUNK = 1024 * 1024


def _safe_name(name: str, *, directory: bool = False) -> str:
    """Require canonical POSIX relative paths, also rejecting Windows escapes."""
    if not isinstance(name, str) or not name or "\x00" in name or "\\" in name:
        raise CacheIntegrityError(f"unsafe tar member name: {name!r}")
    clean = name[:-1] if directory and name.endswith("/") else name
    if clean.startswith("./"):
        clean = clean[2:]  # conventional tar -C DIR . prefix; reject interior dot parts
    if (not clean or clean.startswith("/") or
            any(part in ("", ".", "..") or ":" in part for part in clean.split("/"))):
        raise CacheIntegrityError(f"unsafe tar member name: {name!r}")
    return clean


def _source_files(source: Path):
    """Visit regular files only; reject symlinks and unreadable subdirectories."""
    if source.is_symlink():
        raise CacheIntegrityError(f"archive source is a symlink: {source}")
    if source.is_file():
        yield _safe_name(source.name), source
    elif source.is_dir():
        def onerror(error):
            raise error
        for root, dirs, files in os.walk(source, followlinks=False, onerror=onerror):
            dirs.sort()
            files.sort()
            parent = Path(root)
            for name in dirs:
                if (parent / name).is_symlink():
                    raise CacheIntegrityError(f"symlink directory in archive source: {parent / name}")
            for name in files:
                path = parent / name
                if path.is_symlink() or not stat.S_ISREG(path.lstat().st_mode):
                    raise CacheIntegrityError(f"non-regular file in archive source: {path}")
                yield _safe_name(path.relative_to(source).as_posix()), path
    else:
        raise CacheIntegrityError(f"archive source must be a file or directory: {source}")


def _add_tar_files(archive, source):
    total = count = 0
    for name, source_path in _source_files(source):
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(source_path, flags)
        with os.fdopen(fd, "rb") as handle:
            before = os.fstat(handle.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise CacheIntegrityError(f"archive input is not regular: {source_path}")
            info = tarfile.TarInfo(name)
            info.size, info.mtime, info.mode = before.st_size, 0, 0o644
            archive.addfile(info, handle)
            after = os.fstat(handle.fileno())
            if (after.st_size != before.st_size or after.st_mtime_ns != before.st_mtime_ns):
                raise CacheIntegrityError(f"archive input changed during packing: {source_path}")
            total += info.size
            count += 1
    return total, count


def pack(source: Path, out: Path) -> dict:
    """Write a portable, uncompressed tar with bounded in-memory file buffers.

    Directory contents are archived relative to the root (no leading root dir).
    Output is published without overwriting another writer's file.
    """
    source, out = Path(source), Path(out)
    if out.exists() or out.is_symlink():
        raise FileExistsError(f"archive output already exists: {out}")
    if source.is_dir():
        root = source.resolve()
        if out.resolve().is_relative_to(root):
            raise ValueError("archive output must not be inside source directory")
    partial = out.with_name(out.name + ".partial")
    created, total, count = False, 0, 0
    try:
        with tarfile.open(partial, mode="x") as archive:
            created = True
            total, count = _add_tar_files(archive, source)
        with partial.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        os.link(partial, out)
    finally:
        if created:
            partial.unlink(missing_ok=True)
    return {"schema": "queryu-archive/1", "path": str(out), "files": count,
            "bytes": total, "sha256": digest}


@contextmanager
def temporary_tar(source: Path, *, spool_limit=8 << 20, max_bytes=None, level=6, directory=None):
    """Stream an ordinary tar directly into a temporary compressed cache."""
    source = Path(source)
    if source.is_dir() and Path(directory or tempfile.gettempdir()).resolve().is_relative_to(source.resolve()):
        raise ValueError("temporary directory must not be inside archive source")
    with temporary_compressed(spool_limit=spool_limit, max_bytes=max_bytes,
                              level=level, directory=directory) as payload:
        with tarfile.open(fileobj=payload, mode="w|") as archive:
            _add_tar_files(archive, source)
        payload._seal()
        yield payload


def _scan(path: Path, *, selected: str | None = None,
          partial: Path | None = None, max_bytes: int = 1 << 30) -> list[dict]:
    """Read and hash all bodies; stage one requested member but never publish it."""
    if type(max_bytes) is not int or max_bytes < 0:
        raise ValueError("max_bytes must be a nonnegative integer")
    names: set[str] = set()
    records = []
    try:
        with tarfile.open(path, mode="r|") as archive:
            for member in archive:
                if member.isdir() and member.name in (".", "./"):
                    continue  # conventional archive root
                name = _safe_name(member.name, directory=member.isdir())
                if name in names:
                    raise CacheIntegrityError(f"duplicate tar member: {name}")
                names.add(name)
                if member.isdir():
                    continue
                if not member.isfile():
                    raise CacheIntegrityError(f"non-regular tar member: {name}")
                if member.size < 0:
                    raise CacheIntegrityError(f"invalid tar member size: {name}")
                if name == selected and member.size > max_bytes:
                    raise CacheIntegrityError(f"member exceeds --max-bytes: {name}")
                source = archive.extractfile(member)
                if source is None:
                    raise CacheIntegrityError(f"missing tar body: {name}")
                digest, count = hashlib.sha256(), 0
                with source, (open(partial, "wb") if partial is not None and name == selected
                              else nullcontext()) as dest:
                    while block := source.read(_CHUNK):
                        digest.update(block)
                        count += len(block)
                        if dest is not None:
                            dest.write(block)
                if count != member.size:
                    raise CacheIntegrityError(f"truncated tar member: {name}")
                records.append({"name": name, "bytes": count, "sha256": digest.hexdigest()})
            # tarfile can silently ignore missing terminators or appended garbage.
            # Require two zero end blocks and zero-only padding after the last body.
            with Path(path).open("rb") as handle:
                handle.seek(archive.offset)
                if handle.read(1024) != bytes(1024):
                    raise CacheIntegrityError("missing tar end markers")
                while padding := handle.read(_CHUNK):
                    if any(padding):
                        raise CacheIntegrityError("nonzero data after tar end markers")
    except (tarfile.TarError, EOFError, OSError) as exc:
        raise CacheIntegrityError(f"invalid tar archive: {exc}") from exc
    return records


def list_entries(archive: Path) -> list[dict]:
    """Verify/read all regular file bodies and return JSON-friendly entries."""
    return _scan(Path(archive))


def get(archive: Path, member: str, out: Path, *, max_bytes: int = 1 << 30,
        sha256: str | None = None, archive_sha256: str | None = None) -> dict:
    """Extract one file with no-overwrite publication after whole-archive checks.

    A tar header checksum does not authenticate file contents. Supply a trusted
    sha256 and/or archive_sha256 to detect same-length tampering.
    """
    member = _safe_name(member)
    archive, out = Path(archive), Path(out)
    if out.exists() or out.is_symlink():
        raise FileExistsError(f"archive output already exists: {out}")
    for digest in (sha256, archive_sha256):
        if digest is not None and (not isinstance(digest, str) or re.fullmatch("[0-9a-f]{64}", digest) is None):
            raise ValueError("expected SHA-256 must be 64 lowercase hexadecimal characters")
    if archive_sha256 is not None:
        with archive.open("rb") as handle:
            actual = hashlib.file_digest(handle, "sha256").hexdigest()
        if actual != archive_sha256:
            raise CacheIntegrityError("tar archive sha256 mismatch")
    # Unique temporary name avoids touching another writer's .partial file.
    with tempfile.NamedTemporaryFile(dir=out.parent, prefix=f".{out.name}.",
                                     suffix=".partial", delete=False) as staging:
        partial = Path(staging.name)
    try:
        entries = _scan(archive, selected=member, partial=partial, max_bytes=max_bytes)
        result = next((entry for entry in entries if entry["name"] == member), None)
        if result is None:
            raise CacheIntegrityError(f"member not found in tar: {member}")
        if sha256 is not None and result["sha256"] != sha256:
            raise CacheIntegrityError(f"tar member sha256 mismatch: {member}")
        os.link(partial, out)
    finally:
        partial.unlink(missing_ok=True)
    return {"schema": "queryu-archive-member/1", "path": str(out), **result}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="queryu.py archive", description="📦 Stream plain tar pack/list/get")
    commands = parser.add_subparsers(dest="command", required=True)
    cp = commands.add_parser("pack", help="pack a file/directory as plain tar")
    cp.add_argument("source", type=Path)
    cp.add_argument("--out", type=Path, required=True)
    cl = commands.add_parser("list", help="validate and list all regular files as JSONL")
    cl.add_argument("archive", type=Path)
    cg = commands.add_parser("get", help="extract one verified regular member")
    cg.add_argument("archive", type=Path)
    cg.add_argument("member")
    cg.add_argument("--out", type=Path)
    cg.add_argument("--max-bytes", type=int, default=1 << 30)
    cg.add_argument("--sha256", help="trusted SHA-256 of member body")
    cg.add_argument("--archive-sha256", help="trusted SHA-256 of complete tar")
    args = parser.parse_args(argv)
    try:
        if args.command == "pack":
            print(json.dumps(pack(args.source, args.out), ensure_ascii=False))
        elif args.command == "list":
            for entry in list_entries(args.archive):
                print(json.dumps(entry, ensure_ascii=False))
        else:
            print(json.dumps(get(args.archive, args.member,
                                 args.out or Path(args.member).name,
                                 max_bytes=args.max_bytes, sha256=args.sha256,
                                 archive_sha256=args.archive_sha256), ensure_ascii=False))
    except (CacheIntegrityError, OSError, ValueError) as exc:
        print(f"queryu archive: {exc}", file=sys.stderr)
        return 2
    return 0

archive_pack, archive_list, archive_get, _archive_main = pack, list_entries, get, main


class Cache(_Cache):
    """Original acquisition API; retain checkout provenance and timestamp hooks."""

    def _version(self) -> str | None:
        return self.source_version if self.source_version is not None else code_version()

    def _now(self) -> str:
        return now()


class OfflineMiss(RuntimeError):
    """オフラインモードで、キャッシュにないページを要求した。"""


def wait_seconds(value) -> float:
    wait = float(value)
    if not math.isfinite(wait) or wait < 0:
        raise ValueError("待ち時間は 0 以上の有限の秒数")
    return wait


class HTTPStatusError(RuntimeError):
    """4xx・5xx の応答（404 は「空」として扱うので PoliteFetcher からは出ない）。"""

    def __init__(self, response: "Response"):
        self.response = response
        super().__init__(f"HTTP {response.status_code}: {response.url}")


def _header_map(headers) -> email.message.Message:
    """大文字小文字を区別しないヘッダー（``.get("etag")`` で ``ETag`` が引ける）。"""
    msg = email.message.Message()
    for name, value in (headers.items() if headers is not None else ()):
        msg[name] = value
    return msg


class Request:
    """``HandlerClient`` の handler に渡す要求（url と、大文字小文字を区別しない headers）。"""

    def __init__(self, url: str, headers=None):
        self.url, self.headers = url, _header_map(headers or {})


class Response:
    """取得の結果。``status_code``・``content``（bytes）・``headers``・``raise_for_status()`` を持つ。"""

    def __init__(self, status_code: int, content: bytes = b"", headers=None, *, text: str | None = None, url: str = ""):
        self.status_code = int(status_code)
        self.content = text.encode("utf-8") if text is not None else bytes(content)
        self.headers = _header_map(headers)
        self.url = url

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise HTTPStatusError(self)


class UrllibClient:
    """Standard library HTTP GET; optionally limit reading of binary bodies."""

    def __init__(self, headers=None, timeout: float = 30, opener=None):
        self.headers, self.timeout = dict(headers or {}), timeout
        # Keep standard environment proxies and redirect handling (legacy contract).
        self.opener = opener or urllib.request.build_opener()

    def get(self, url: str, headers=None, *, max_bytes: int | None = None) -> Response:
        if max_bytes is not None and (type(max_bytes) is not int or max_bytes < 1):
            raise ValueError("max_bytes must be a positive integer")
        request = urllib.request.Request(url, headers={**self.headers, **dict(headers or {})}, method="GET")

        def read_body(handle):
            raw = handle.read(max_bytes + 1) if max_bytes is not None else handle.read()
            if max_bytes is not None and len(raw) > max_bytes:
                raise ValueError(f"HTTP body exceeds max_bytes={max_bytes}")
            return raw

        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                return Response(response.status, read_body(response), response.headers, url=response.geturl())
        except urllib.error.HTTPError as error:
            with error:
                body = read_body(error) if error.fp is not None else b""
            return Response(error.code, body, error.headers, url=url)


class HandlerClient:
    """Offline test transport; handler(Request) -> Response."""

    def __init__(self, handler):
        self.handler = handler

    def get(self, url: str, headers=None) -> Response:
        return self.handler(Request(url, headers))


class PoliteFetcher:
    def __init__(self, cache: Cache | None, wait: float = 3.0, *, offline: bool = False, client=None):
        """Cache may be omitted for one-shot HTML/binary fetch (not offline)."""
        if cache is None and offline:
            raise ValueError("オフラインで読むにはキャッシュが要る")
        self.cache, self.wait, self.offline = cache, wait_seconds(wait), offline
        self._client = client
        self.requests = 0
        self._latest = cache.latest() if cache is not None else {}

    @property
    def client(self):
        if self._client is None:
            self._client = UrllibClient(headers={"User-Agent": UA}, timeout=30)
        return self._client

    def get(self, key: str, url: str, group: str, *, live: bool = False) -> str:
        """Legacy HTML API: always return UTF-8 text, preserving existing storage."""
        return self._get(key, url, group, live=live, binary=False).decode("utf-8")

    def get_bytes(self, key: str, url: str, group: str, *, live: bool = False,
                  max_bytes: int = 8 * 1024 * 1024, media_type: str | None = None) -> bytes:
        """Fetch/cache original bytes, with explicit size and provenance bounds.

        Generic acquisition/storage belongs here. CCCC is an optional separate
        publication store, not the transport or a dependency.
        """
        if type(max_bytes) is not int or not 1 <= max_bytes <= 64 * 1024 * 1024:
            raise ValueError("max_bytes must be in [1,67108864]")
        if media_type is not None and (not isinstance(media_type, str) or
                re.fullmatch(r"[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+", media_type) is None):
            raise ValueError("media_type must be an unparameterized MIME type")
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
            raise ValueError("get_bytes requires a concrete HTTPS source URL without credentials or fragment")
        return self._get(key, url, group, live=live, binary=True,
                         max_bytes=max_bytes, media_type=media_type)

    def _get(self, key, url, group, *, live=False, binary=False,
             max_bytes=None, media_type=None):
        cached = self._latest.get(key)
        if cached and binary:
            if cached.get("url") != url or cached.get("group") != group:
                raise CacheIntegrityError("binary cache key conflicts with source URL or group")
            if cached.get("format") != "binary":
                raise CacheIntegrityError("binary key resolves to an HTML page cache entry")
            if media_type is not None and cached.get("media_type") != media_type:
                raise CacheIntegrityError("binary cache MIME disagrees with requested MIME")
        if cached and not binary and cached.get("format") == "binary":
            raise CacheIntegrityError("binary cache entry cannot be decoded through the HTML API")

        def saved():
            raw = self.cache.body_bytes(cached)
            if binary and len(raw) > max_bytes:
                raise ValueError(f"cached binary body exceeds max_bytes={max_bytes}")
            return raw

        if cached and not live:
            return saved()
        if self.offline:
            if cached:
                return saved()
            raise OfflineMiss(f"{key} はキャッシュにない（オフライン）")

        headers = {}
        if cached and cached.get("last_modified"):
            headers["If-Modified-Since"] = cached["last_modified"]
        if cached and cached.get("etag"):
            headers["If-None-Match"] = cached["etag"]
        if self.requests:
            time.sleep(self.wait)
        self.requests += 1
        client = self.client
        # Real urllib transport limits reads before materializing the HTTP body;
        # test transports retain their existing two-argument protocol.
        if binary and isinstance(client, UrllibClient):
            response = client.get(url, headers=headers, max_bytes=max_bytes)
        else:
            response = client.get(url, headers=headers)
        if response.status_code == 304:
            if not cached:
                raise ValueError("304 without an existing cached resource")
            if self.cache is not None:
                receipt = {"key": key, "url": url, "group": group, "status": 304,
                           "fetched_at": now(), "code_version": code_version()}
                if binary:
                    receipt["format"] = "binary"
                self.cache.record(receipt)
            return saved()
        if binary and response.status_code != 200:
            response.raise_for_status()
            raise ValueError("unexpected binary HTTP status")
        if response.status_code not in (200, 404):
            response.raise_for_status()
        raw = response.content if response.status_code == 200 else b""
        if binary and len(raw) > max_bytes:
            raise ValueError(f"HTTP body exceeds max_bytes={max_bytes}")
        if self.cache is not None:
            if binary:
                inferred = (response.headers.get("content-type") or "").split(";", 1)[0].strip()
                selected_mime = media_type or (inferred if re.fullmatch(
                    r"[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+", inferred) else "application/octet-stream")
                self._latest[key] = self.cache.put_bytes(key, url, group, 200, raw,
                                                          response.headers, media_type=selected_mime)
            else:
                self._latest[key] = self.cache.put(key, url, group, response.status_code, raw, response.headers)
        return raw


def build(source, page_list, fetcher: PoliteFetcher, live_groups=()) -> dict:
    """ページを集めて BlueProbe の source で読み、group ごとの結果を返す。"""
    from blueprobe import merge, new_report

    by_group: dict[str, dict] = {}
    for key, url, group in page_list:
        html = fetcher.get(key, url, group, live=group in live_groups)
        merge(by_group.setdefault(group, new_report()), source.parse(html, url) if html else new_report())
    return by_group


def write_dataset(path: Path, records: list[dict], meta: dict, rebuilt=None) -> None:
    """記録を key でマージして書き出し、隣に manifest を置く（同じ key は新しい方を採用）。

    rebuilt(record) -> bool: 今回すべて作り直した範囲か。既存の記録のうち、この範囲にあって今回の記録にないものは
    消す（解析ルールを直したあと、前の規則で採用した記録が残らないように）。消した件数は manifest の removed に残す。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    merged, new_keys, removed = {}, {r["key"] for r in records}, 0
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if rebuilt is not None and rebuilt(r) and r["key"] not in new_keys:
                removed += 1
                continue
            merged[r["key"]] = r
    for r in records:
        merged[r["key"]] = r
    rows = sorted(merged.values(), key=lambda r: (r.get("date", ""), r["key"]))
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    body = path.read_bytes()
    meta = {**meta, "records": len(rows), "removed": removed, "sha256": hashlib.sha256(body).hexdigest(),
            "generated_at": now(), "code_version": code_version()}
    path.with_suffix(".manifest.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _years(spec: str) -> list[int]:
    a, _, b = spec.partition("-")
    return list(range(int(a), int(b or a) + 1))


# どの key が「年・月」かは取得元ごとに違うので、呼び出し側が正規表現（名前付きの year・month）で渡す。
# 渡さなければ、どのページも未来の月として分けない。
DEFAULT_FROZEN = Path(__file__).with_name("frozen_seasons.json")


def parse_today(value: str | None) -> dt.date:
    if not value:
        return dt.date.today()
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"日付は YYYY-MM-DD: {value}") from exc


def load_frozen(path: Path) -> set[int]:
    """手動の凍結リスト。ファイルがなければ空（終了した年を推測で足さない）。"""
    path = Path(path)
    if not path.exists():
        return set()
    data = json.loads(path.read_text(encoding="utf-8"))
    seasons = data.get("seasons") if isinstance(data, dict) else None
    if not isinstance(seasons, list):
        raise ValueError('凍結リストは {"seasons": [年, ...]}（年は 1900〜2100 の整数）')
    validate_frozen(seasons)
    return set(seasons)


def validate_frozen(seasons) -> None:
    if any(type(year) is not int or not 1900 <= year <= 2100 for year in seasons):
        raise ValueError("凍結年は 1900〜2100 の整数")


def save_frozen(path: Path, seasons: set[int]) -> None:
    validate_frozen(seasons)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"seasons": sorted(seasons)}
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def live_groups(years: list[int], today: dt.date, frozen: set[int]) -> set[str]:
    """今年以降で、凍結リストに無い年だけを再確認の対象にする。"""
    return {str(year) for year in years if year >= today.year and year not in frozen}


def month_key_pattern(value: str | re.Pattern | None) -> re.Pattern | None:
    """Compile a month-key regex; it must define the named groups ``year`` and ``month``.

    引用符なしで書ける形も受ける: ``YYYY_MM`` のように YYYY（4桁の年）と MM（2桁の月）を置いた見本。
    """
    if value is None or isinstance(value, re.Pattern) and {"year", "month"} <= set(value.groupindex):
        return value
    if "(?P<" not in value and "YYYY" in value and "MM" in value:
        value = re.escape(value).replace("YYYY", r"(?P<year>\d{4})", 1).replace("MM", r"(?P<month>\d{2})", 1)
    pattern = re.compile(value)
    if not {"year", "month"} <= set(pattern.groupindex):
        raise ValueError("月の key の正規表現には (?P<year>...) と (?P<month>...) が要る")
    return pattern


def split_future_months(pages, today: dt.date, month_key: str | re.Pattern | None = None):
    """まだ来ていない月のページを分ける。``month_key`` に当たらないページはそのまま残す。"""
    kept, future = [], []
    pattern = month_key_pattern(month_key)
    for page in pages:
        match = pattern.fullmatch(str(page[0])) if pattern is not None else None
        if match and (int(match["year"]), int(match["month"])) > (today.year, today.month):
            future.append(page)
        else:
            kept.append(page)
    return kept, future


def acquire_required(select, fetch, *, observations=None, max_requests=32):
    """Acquire only the fact keys still requested by a caller's selection policy.

    select(observations) returns an ordered list/tuple of required keys.
    fetch(key) returns {"state": "observed", "value": ..., "source": ...}
    or {"state": "unavailable", "reason": ..., "source": ...}. The caller
    supplies the evidence locator, identity/freshness checks and transport;
    this function does not infer truth, prove absence or persist a new cache.

    Re-select after each acquisition. An unavailable key is not fetched twice
    in one observation scope; it remains unavailable rather than false.
    A selection that returns no keys is not proof of successful validation.
    Unexpected callback/integrity errors propagate instead of being hidden.
    Use a fresh scope for changed input identities or explicit retry.
    """
    if not callable(select) or not callable(fetch):
        raise TypeError("select and fetch must be callable")
    if type(max_requests) is not int or max_requests < 0:
        raise ValueError("max_requests must be a nonnegative integer")
    if observations is None:
        observations = {}
    if not isinstance(observations, dict):
        raise ValueError("observations must be an object")

    def key_ok(key):
        return isinstance(key, str) and bool(key.strip())

    def record_ok(record):
        if (not isinstance(record, dict) or not key_ok(record.get("source"))
                or record.get("state") not in ("observed", "unavailable")):
            raise ValueError("an observation needs a state and source")
        if record["state"] == "observed":
            if "value" not in record or "reason" in record:
                raise ValueError("an observed fact needs a value and no unavailable reason")
        elif "value" in record or not key_ok(record.get("reason")):
            raise ValueError("an unavailable fact needs a reason and no value")

    records = copy.deepcopy(observations)
    for key, record in records.items():
        if not key_ok(key):
            raise ValueError("observation keys must be nonempty strings")
        record_ok(record)
    attempted = []
    while True:
        required = select(copy.deepcopy(records))
        if not isinstance(required, (list, tuple)) or not all(key_ok(key) for key in required):
            raise ValueError("select must return an ordered list of nonempty fact keys")
        required = list(dict.fromkeys(required))
        unresolved = [key for key in required
                      if key not in records or records[key]["state"] != "observed"]
        pending = [key for key in required if key not in records]
        if not required:
            stop = "selection_empty"
        elif not pending:
            stop = "no_new_keys"
        elif len(attempted) >= max_requests:
            stop = "budget"
        else:
            key = pending[0]
            record = fetch(key)
            record_ok(record)
            records[key] = copy.deepcopy(record)
            attempted.append(key)
            continue
        return {"observations": records, "attempted": attempted, "requested": required,
                "unresolved": unresolved, "unattempted": pending, "stop": stop}


def acquisition_plan(pages, cache: Cache | None, *, live: set[str], wait: float, today: dt.date,
                     frozen: set[int], future, offline: bool = False) -> dict:
    """キャッシュの来歴だけで、取得の内訳を数える。ネットワークには出ない。キャッシュなしなら全部が新規。"""
    wait = wait_seconds(wait)
    latest = cache.latest() if cache is not None else {}
    cached = conditional = unconditional = new = 0
    for key, _url, group in pages:
        if key in latest and (offline or group not in live):
            cached += 1
        elif key in latest and (latest[key].get("etag") or latest[key].get("last_modified")):
            conditional += 1
        elif key in latest:
            unconditional += 1
        else:
            new += 1
    requests = 0 if offline else conditional + unconditional + new
    gaps = max(requests - 1, 0)
    return {
        "today": today.isoformat(),
        "frozen": sorted(frozen),
        "live": [] if offline else sorted(live),
        "cached": cached,
        "conditional": conditional,
        "unconditional": unconditional,
        "new": new,
        "future": len(future),
        "requests": requests,
        "offline": offline,
        "offline_missing": new if offline else 0,
        "wait": wait,
        "gaps": gaps,
        "estimated_wait_seconds": wait * gaps,
    }


def format_plan(plan: dict) -> str:
    frozen = ", ".join(str(year) for year in plan["frozen"]) or "なし"
    return "\n".join([
        "観測:",
        f"  日付: {plan['today']}",
        f"  凍結シーズン: {frozen}",
        f"  再確認の対象年: {', '.join(plan['live']) or 'なし'}",
        f"  キャッシュ済み（再確認しない）: {plan['cached']}",
        f"  条件付きGET: {plan['conditional']}",
        f"  再確認（条件なし）: {plan['unconditional']}",
        f"  新規: {plan['new']}",
        f"  未来の月（取得しない）: {plan['future']}",
        f"  オフラインで不足するページ: {plan['offline_missing']}",
        "解釈:",
        f"  待ち時間の見積もり: {plan['estimated_wait_seconds']:g} 秒"
        f"（間隔 {plan['wait']:g} 秒を {plan['gaps']} 回足した値）",
    ])

# ──── share ───────────────────────────────────────────────────────────────────────────────────────────────
# Query, share and supply a QueRyu cache: stdlib only, next to cache_core.
#
# - ``query(cache, ...)``: select manifest rows by key/url glob, group, status and
#   fetched_at range; latest per key by default, every acquisition with ``history``.
# - ``export_bundle`` / ``import_bundle``: hand verified bodies and their manifest
#   rows to another checkout or person as one ``.tar`` (``queryu-bundle/1``), so
#   they extract without fetching again. Import re-verifies every body and never
#   overwrites an existing blob or row. 📜 ``spell=64|128|4096`` writes or reads the
#   same tar, deflated, as text (ふっかつのじゅもん, CaChereCyCle's spell, vendored):
#   to paste it where only text goes. The bundle's SHA-256 is the tar's either way.
# - ``iter_snapshots`` / ``aiter_snapshots``: supply ``html-snapshot/1`` records to an
#   extractor (BlueProbe) synchronously or from asyncio, in query order.
# - ``fetch_many``: polite acquisition across several hosts at once: one request at
#   a time per host with the wait between them, hosts in parallel, every response
#   stored through ``Cache.put`` with provenance.

BUNDLE_SCHEMA = "queryu-bundle/1"


def _share_rows(cache: _Cache) -> list[dict]:
    if not cache.manifest.exists():
        return []
    return [json.loads(line) for line in cache.manifest.read_text(encoding="utf-8").splitlines() if line.strip()]


def _share_time(value):
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        stamp = value
    else:
        stamp = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=dt.timezone.utc)


def _share_query(cache: _Cache, *, key: str | None = None, url: str | None = None, group: str | None = None,
          status=None, since=None, until=None, history: bool = False, with_body: bool = True) -> list[dict]:
    """Manifest rows matching every given condition, in manifest order.

    ``key`` / ``url`` are shell globs (``npb_calendar:2024_*``), ``status`` an int or
    a collection of ints, ``since`` / ``until`` ISO times (inclusive) on
    ``fetched_at``. Without ``history`` only the latest row per key survives
    (after filtering by time, so ``until`` asks "as of then"). ``with_body`` keeps
    only rows that carry a body (status 200/404), as ``Cache.latest`` does.
    """
    statuses = None if status is None else ({status} if isinstance(status, int) else set(status))
    start, end = _share_time(since), _share_time(until)
    out = []
    latest = {}
    for position, row in enumerate(_share_rows(cache)):
        if with_body and row.get("status") not in (200, 404):
            continue
        if key is not None and not fnmatch.fnmatchcase(str(row.get("key", "")), key):
            continue
        if url is not None and not fnmatch.fnmatchcase(str(row.get("url", "")), url):
            continue
        if group is not None and row.get("group") != group:
            continue
        if statuses is not None and row.get("status") not in statuses:
            continue
        if start or end:
            fetched = _share_time(row.get("fetched_at")) if row.get("fetched_at") else None
            if fetched is None or (start and fetched < start) or (end and fetched > end):
                continue
        if history:
            out.append(row)
        else:
            latest[row["key"]] = (position, row)
    if history:
        return out
    return [row for _, row in sorted(latest.values(), key=lambda item: item[0])]


def _spell():
    """📜 CaChereCyCle's spell / unspell (vendor/cacherecycle.py, locked in vendor.lock.json), read only when asked."""
    name = "queryu_cacherecycle"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().with_name("vendor") / "cacherecycle.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _bundle_created_at() -> str:
    """Timestamp for a new export; tests fix it when comparing distinct encodings."""
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def export_bundle(cache: _Cache, entries: list[dict], path: Path, *, spell: int | None = None) -> dict:
    """Export verified blobs as queryu-bundle/1, without replacing an existing path.

    A plain tar is written directly to disk. Spell exports stream tar bytes into
    temporary DEFLATE storage; CCCC only receives the compressed bytes.
    The returned sha256 always identifies the tar, not its spell encoding.
    """
    path = Path(path)
    if path.exists() or path.is_symlink():
        raise FileExistsError(f"bundle already exists: {path}")
    rows, files = [], {}
    for entry in entries:
        cache.body_bytes(entry)  # strict verification before publication, including stored gzip
        rows.append(entry)
        files[entry["file"]] = cache._body_path(entry["file"])  # paths, never all gzip bytes
    manifest = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode("utf-8")
    header = json.dumps({"schema": BUNDLE_SCHEMA, "entries": len(rows), "blobs": len(files),
                         "created_at": _bundle_created_at(),
                         "source_version": cache.source_version}, ensure_ascii=False).encode("utf-8")

    def add_members(archive):
        for name, data in (("bundle.json", header), ("manifest.jsonl", manifest)):
            info = tarfile.TarInfo(name)
            info.size, info.mtime, info.mode = len(data), 0, 0o644
            archive.addfile(info, io.BytesIO(data))
        for name, source in sorted((f"blobs/{Path(f).name}", p) for f, p in files.items()):
            with source.open("rb") as stream:
                info = tarfile.TarInfo(name)
                info.size, info.mtime, info.mode = os.fstat(stream.fileno()).st_size, 0, 0o644
                archive.addfile(info, stream)

    temporary = path.with_name(path.name + ".partial")
    created = False
    try:
        if spell is None:
            # tarfile opens the destination exclusively and streams members to disk.
            with tarfile.open(temporary, mode="x") as archive:
                created = True
                add_members(archive)
            with temporary.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
        else:
            with temporary_compressed(level=9, directory=path.parent) as payload:
                with tarfile.open(fileobj=payload, mode="w|") as archive:
                    add_members(archive)
                digest = payload.sha256
                text = payload.spell(spell) + "\n"
            with temporary.open("xb") as stream:
                created = True
                stream.write(text.encode("utf-8"))
        # Like Cache.put(), publish without overwriting a racing export.
        os.link(temporary, path)
    finally:
        if created:
            temporary.unlink(missing_ok=True)
    out = {"schema": BUNDLE_SCHEMA, "path": str(path), "entries": len(rows), "blobs": len(files),
           "sha256": digest}
    return out if spell is None else out | {"spell": spell, "characters": sum(not c.isspace() for c in text)}


def import_bundle(cache: _Cache, path: Path, *, spell: int | None = None) -> dict:
    """Add a bundle's bodies and rows to ``cache``; returns added / already_present counts.

    Every body is re-verified against its row (sha256 and length) before
    anything is written. Blobs are published without overwriting; a row whose
    key, sha256 and fetched_at are already present is skipped. Imported rows get
    ``imported_from`` (the bundle's SHA-256) and keep their original provenance.
    📜 ``spell`` (64, 128 or 4096): ``path`` holds the bundle as a spell.
    """
    raw = Path(path).read_bytes()
    if spell is not None:
        try:
            inflate = zlib.decompressobj()
            raw = inflate.decompress(_spell().unspell(raw.decode("utf-8"), spell), 1 << 30)
            if not inflate.eof or inflate.unconsumed_tail or inflate.unused_data:
                raise ValueError("truncated, over 1 GiB or with trailing data")
        except (UnicodeDecodeError, ValueError, zlib.error) as exc:
            raise CacheIntegrityError(f"not a bundle's spell of {spell}: {exc}") from exc
    digest = hashlib.sha256(raw).hexdigest()
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
        members = {m.name: m for m in archive.getmembers()}
        if any(not m.isfile() or m.name.startswith("/") or ".." in Path(m.name).parts for m in members.values()):
            raise CacheIntegrityError("bundle members must be plain relative files")
        header = json.loads(archive.extractfile(members["bundle.json"]).read())
        if header.get("schema") != BUNDLE_SCHEMA:
            raise CacheIntegrityError("not a queryu-bundle/1")
        rows = [json.loads(line) for line in archive.extractfile(members["manifest.jsonl"]).read()
                .decode("utf-8").splitlines() if line.strip()]
        bodies = {}
        for row in rows:
            name = f"blobs/{Path(row['file']).name}"
            if name not in members:
                raise CacheIntegrityError(f"bundle is missing {name}")
            blob = archive.extractfile(members[name]).read()
            try:
                content = gzip.decompress(blob)
            except (OSError, EOFError) as exc:
                raise CacheIntegrityError(f"bundle blob is not gzip: {name}") from exc
            if len(content) != row.get("bytes") or hashlib.sha256(content).hexdigest() != row.get("sha256"):
                raise CacheIntegrityError(f"bundle body does not match its row: {row.get('key')!r}")
            bodies[row["file"]] = blob
    seen = {(r.get("key"), r.get("sha256"), r.get("fetched_at")) for r in _share_rows(cache)}
    added = present = 0
    cache.root.mkdir(parents=True, exist_ok=True)
    for row in rows:
        target = cache._body_path(row["file"])
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "xb") as stream:
                stream.write(bodies[row["file"]])
        cache.body_bytes(row)  # the published blob must verify in this cache too
        identity = (row.get("key"), row.get("sha256"), row.get("fetched_at"))
        if identity in seen:
            present += 1
            continue
        cache.record({**row, "imported_from": digest})
        seen.add(identity)
        added += 1
    return {"added": added, "already_present": present, "bundle_sha256": digest}


def iter_snapshots(cache: _Cache, entries: list[dict]):
    """``html-snapshot/1`` records in the given order (verified by ``Cache.snapshot``)."""
    for entry in entries:
        yield cache.snapshot(entry)


async def aiter_snapshots(cache: _Cache, entries: list[dict], *, concurrency: int = 4):
    """The same records from asyncio: verification/decompression runs in threads, order kept."""
    if type(concurrency) is not int or concurrency < 1:
        raise ValueError("concurrency must be a positive integer")
    entries = list(entries)
    for start in range(0, len(entries), concurrency):
        batch = entries[start:start + concurrency]
        for snapshot in await asyncio.gather(*(asyncio.to_thread(cache.snapshot, e) for e in batch)):
            yield snapshot


def fetch_many(cache: _Cache, requests: list[tuple[str, str, str]], *, client, wait: float = 3.0,
               max_hosts: int = 4) -> list[dict]:
    """Fetch ``(key, url, group)`` rows: hosts in parallel, one request at a time per host.

    ``client`` is QueRyu's ``UrllibClient`` / ``HandlerClient`` (``get(url, headers)`` ->
    ``Response`` with ``status_code``, ``content``, ``headers``). Per host, requests run in the given order with ``wait``
    seconds between them, the same politeness as ``PoliteFetcher``; different hosts
    do not wait for each other. 200/404 bodies are stored with ``Cache.put``; other
    statuses are recorded without a body. Returns one row per request, in order.
    """
    if not isinstance(wait, (int, float)) or wait < 0 or wait != wait or wait == float("inf"):
        raise ValueError("wait must be a finite number >= 0")
    by_host: dict[str, list[int]] = {}
    for index, (_, url, _) in enumerate(requests):
        host = urllib.parse.urlsplit(url).netloc
        if not host:
            raise ValueError(f"absolute URL required: {url!r}")
        by_host.setdefault(host, []).append(index)
    results: list[dict | None] = [None] * len(requests)
    lock = threading.Lock()  # one manifest writer at a time; network stays outside the lock

    def run_host(indexes):
        for position, index in enumerate(indexes):
            if position:
                time.sleep(wait)
            key, url, group = requests[index]
            try:
                response = client.get(url, {})
                status, body = response.status_code, response.content
                headers = {k: response.headers.get(k) for k in ("last-modified", "etag") if response.headers.get(k)}
            except Exception as error:  # recorded, not hidden; other hosts continue
                results[index] = {"key": key, "url": url, "status": None, "error": type(error).__name__}
                continue
            with lock:
                if status in (200, 404):
                    results[index] = cache.put(key, url, group, status, body, headers)
                else:
                    row = {"key": key, "url": url, "group": group, "status": status,
                           "fetched_at": cache._now(), "code_version": cache._version()}
                    cache.record(row)
                    results[index] = row

    async def _run():
        semaphore = asyncio.Semaphore(max_hosts)

        async def one(indexes):
            async with semaphore:
                await asyncio.to_thread(run_host, indexes)
        await asyncio.gather(*(one(ix) for ix in by_host.values()))

    asyncio.run(_run())
    return results


def verify_cache(cache: _Cache, entries: list[dict] | None = None) -> dict:
    """Verify stored gzip bodies and recorded sha256/bytes for entries in cache.

    Calls ``cache.body_bytes(entry)`` for every entry referencing a body blob.
    Returns a dictionary summarizing total, verified, corrupted counts and error details.
    """
    if entries is None:
        entries = _share_query(cache, history=True)
    total = verified = corrupted = 0
    errors = []
    for entry in entries:
        if not entry.get("file"):
            continue
        total += 1
        try:
            cache.body_bytes(entry)
            verified += 1
        except (CacheIntegrityError, OSError) as error:
            corrupted += 1
            errors.append({
                "key": entry.get("key"),
                "file": entry.get("file"),
                "error": str(error),
            })
    return {
        "total": total,
        "verified": verified,
        "corrupted": corrupted,
        "errors": errors,
    }


def _share_main(argv=None) -> int:
    """``query`` prints rows; ``export`` bundles 200/404 rows; ``import`` adds one; ``verify`` checks integrity."""
    import argparse
    import sys
    parser = argparse.ArgumentParser(prog="queryu.py share", description="🗃️ Query, share and supply a QueRyu cache (stdlib only)")
    parser.add_argument("--cache", required=True, type=Path, help="📁 QueRyu cache directory")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, about in (("query", "🔎 matching rows as JSON lines, bodyless ones (304, 5xx, errors) too"),
                        ("export", "📦 bundle the matching 200/404 rows"),
                        ("verify", "✅ check the bodies of the matching rows (exit 3 when none match)")):
        command = sub.add_parser(name, help=about)
        command.add_argument("--key", help="🔑 key glob, e.g. npb_calendar:2024_*")
        command.add_argument("--url", help="🌐 URL glob")
        command.add_argument("--group", help="🗂️ exact group")
        command.add_argument("--status", type=int, action="append", help="🔢 HTTP status, repeatable")
        command.add_argument("--since", help="🕐 ISO time on fetched_at, inclusive")
        command.add_argument("--until", help="🕐 ISO time on fetched_at, inclusive (\"as of then\" without --history)")
        command.add_argument("--history", action="store_true", help="🕰️ every row, not only the latest per key")
        if name == "export":
            command.add_argument("--out", required=True, type=Path, help="📦 bundle file to write")
            command.add_argument("--spell", type=int, choices=(64, 128, 4096),
                                 help="📜 write it as a spell (text: 64 hiragana · 128 kana · 4096 kanji)")
    command = sub.add_parser("import", help="📥 add one bundle to the cache")
    command.add_argument("bundle", type=Path, help="📦 bundle from export")
    command.add_argument("--spell", type=int, choices=(64, 128, 4096), help="📜 the bundle is a spell of these characters")
    args = parser.parse_args(argv)
    cache = _Cache(args.cache)
    if args.command == "import":
        print(json.dumps(import_bundle(cache, args.bundle, spell=args.spell), ensure_ascii=False))
        return 0
    # query is an inspection path: it also lists rows without a body (304, 5xx, errors);
    # export packs bodies, so it keeps the 200/404 rows only;
    # verify checks body integrity.
    rows = _share_query(cache, key=args.key, url=args.url, group=args.group, status=args.status,
                 since=args.since, until=args.until,
                 history=args.history or args.command == "verify",
                 with_body=args.command in ("export", "verify"))
    if args.command == "query":
        for row in rows:
            sys.stdout.write(json.dumps(row, ensure_ascii=False) + "\n")
        return 0
    if args.command == "verify":
        result = verify_cache(cache, rows)
        print(json.dumps(result, ensure_ascii=False))
        if result["total"] == 0:
            # An empty selection is usually a typo in --key/--group; do not report it as a clean pass.
            print("error: verify selected no cached bodies; check --key/--url/--group/--status/--since/--until",
                  file=sys.stderr)
            return 3
        return 1 if result["corrupted"] > 0 else 0
    print(json.dumps(export_bundle(cache, rows, args.out, spell=args.spell), ensure_ascii=False))
    return 0


# ──── post ────────────────────────────────────────────────────────────────────────────────────────────────
# 抽出が終わったあとの加工。
#
# 並べ替え（alphabetical / numeric）と、テキスト条件による絞り込みだけを持つ。
# ページの読み取り、DOM パターン表、パターン検出、本文の抽出は BlueProbe が持つ。
# パターンが要るときは ``from blueprobe import detect_pattern, get_pattern`` で読む。
# blueprobe はパッケージではないので、``from blueprobe import ...`` のままにする。
# 検出できない、未知のキー、数値にできない値は、ここで握りつぶさずに呼び出し元へ返す。

POST_SCHEMA = "queryu-pattern-postprocess/1"
_POST_SORT_MODES = {"alphabetical", "numeric"}
_POST_FILTER_OPS = {"contains", "equals", "startswith", "endswith", "regex", "not_contains"}


def _requested_pattern(key: str) -> dict[str, Any]:
    from blueprobe import get_pattern
    try:
        return get_pattern(key)
    except ValueError as original_error:
        if not isinstance(key, str) or not key.strip().lower().startswith("npb_"):
            raise
        try:
            from probelib.npb_patterns import get_pattern as research_pattern
        except ModuleNotFoundError as exc:
            if exc.name not in {"probelib", "probelib.npb_patterns"}:
                raise
            raise original_error from None
        from copy import deepcopy
        return deepcopy(research_pattern(key))


def pattern_for_html(html: str, pattern_key: str | None = None) -> dict[str, Any]:
    from blueprobe import detect_pattern, get_pattern  # パターン判定だけ BlueProbe に任せる（遅延 import）
    """BlueProbe にパターンを聞く。一致しない、または未知のキーは例外のまま返す。"""
    if not isinstance(html, str):
        raise TypeError("html は文字列である必要があります")
    if pattern_key not in (None, "", "auto"):
        pattern = _requested_pattern(pattern_key)
        return {
            "pattern_key": pattern["key"],
            "selector": pattern["selector"],
            "label": pattern["label"],
            "matched_nodes": None,
        }
    matches = detect_pattern(html)
    if not matches:
        raise ValueError("DOM パターンが一致しません")
    top = matches[0]
    pattern = top.get("pattern")
    if not isinstance(pattern, dict) or "key" not in pattern:
        raise ValueError("BlueProbe の検出結果に pattern.key がありません")
    return {
        "pattern_key": pattern["key"],
        "selector": top.get("selector_used") or pattern.get("selector"),
        "label": pattern.get("label", ""),
        "matched_nodes": top.get("matched_nodes"),
    }


def _post_require_text(value: Any, label: str) -> str:
    if value is None:
        raise ValueError(f"{label} が null です")
    if not isinstance(value, str):
        raise TypeError(f"{label} は文字列である必要があります")
    return value


def _alphabetical_key(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def _numeric_key(text: str) -> Decimal:
    normalized = unicodedata.normalize("NFKC", text).strip()
    try:
        number = Decimal(normalized)
    except InvalidOperation as exc:
        raise ValueError(f"数値として並べられません: {text!r}") from exc
    if not number.is_finite():
        raise ValueError(f"数値として並べられません: {text!r}")
    return number


def sort_text(values: list[Any], mode: str) -> list[str]:
    """文字列を alphabetical（NFKC + casefold）または numeric（有限の数）で安定ソートする。"""
    if mode not in _POST_SORT_MODES:
        raise ValueError(f"未知の並べ替えです: {mode!r}")
    texts = [_post_require_text(value, "text") for value in values]
    if mode == "alphabetical":
        return sorted(texts, key=_alphabetical_key)
    return sorted(texts, key=_numeric_key)


def _condition_holds(text: str, condition: dict[str, Any]) -> bool:
    if not isinstance(condition, dict):
        raise TypeError("絞り込み条件はオブジェクトである必要があります")
    op = condition.get("op")
    if op not in _POST_FILTER_OPS:
        raise ValueError(f"未知の絞り込みです: {op!r}")
    expected = _post_require_text(condition.get("value"), "value")
    folded = bool(condition.get("casefold", False))
    left = _alphabetical_key(text) if folded else text
    right = _alphabetical_key(expected) if folded else expected
    if op == "contains":
        return right in left
    if op == "not_contains":
        return right not in left
    if op == "equals":
        return left == right
    if op == "startswith":
        return left.startswith(right)
    if op == "endswith":
        return left.endswith(right)
    flags = re.IGNORECASE if folded else 0
    try:
        return re.search(expected, text, flags) is not None
    except re.error as exc:
        raise ValueError(f"正規表現が不正です: {expected!r}") from exc


def filter_text(values: list[Any], conditions: list[dict[str, Any]]) -> list[str]:
    """条件をすべて満たす文字列だけ残す。条件が空なら並びを変えずにコピーする。"""
    texts = [_post_require_text(value, "text") for value in values]
    if not conditions:
        return list(texts)
    return [text for text in texts if all(_condition_holds(text, condition) for condition in conditions)]


def _post_cell(row: list[Any], column: int) -> str:
    if column < 0 or column >= len(row):
        raise ValueError(f"列 {column} は行の範囲外です（長さ {len(row)}）")
    return _post_require_text(row[column], f"列 {column}")


def _post_copy_table(rows: list[Any]) -> list[list[Any]]:
    copied = []
    for row in rows:
        if not isinstance(row, list):
            raise TypeError("行は配列である必要があります")
        copied.append(list(row))
    return copied


def sort_table(rows: list[list[Any]], *, column: int, mode: str, header: bool = True) -> list[list[Any]]:
    """表を並べ替える。header が真のときは先頭行をヘッダとして動かさない。"""
    if mode not in _POST_SORT_MODES:
        raise ValueError(f"未知の並べ替えです: {mode!r}")
    table = _post_copy_table(rows)
    if not table:
        return []
    body_start = 1 if header else 0
    head, body = table[:body_start], table[body_start:]
    if mode == "alphabetical":
        ordered = sorted(body, key=lambda row: _alphabetical_key(_post_cell(row, column)))
    else:
        ordered = sorted(body, key=lambda row: _numeric_key(_post_cell(row, column)))
    return [*head, *ordered]


def filter_table(
    rows: list[list[Any]], *, column: int, conditions: list[dict[str, Any]], header: bool = True,
) -> list[list[Any]]:
    """テキスト条件でデータ行を残す。header が真のときは先頭行を残す。"""
    table = _post_copy_table(rows)
    if not table:
        return []
    body_start = 1 if header else 0
    head, body = table[:body_start], table[body_start:]
    if not conditions:
        return table
    kept = [row for row in body if all(_condition_holds(_post_cell(row, column), condition) for condition in conditions)]
    return [*head, *kept]


def _post_process(
    payload: dict[str, Any],
    *,
    sort: str | None = None,
    column: int = 0,
    header: bool = True,
    conditions: list[dict[str, Any]] | None = None,
    html: str | None = None,
    pattern_key: str | None = None,
) -> dict[str, Any]:
    """text と tables を絞り込み、並べ替える。html またはパターンキーがあれば BlueProbe に聞く。"""
    if not isinstance(payload, dict):
        raise TypeError("入力はオブジェクトである必要があります")
    conditions = list(conditions or [])
    text = payload.get("text", [])
    tables = payload.get("tables", [])
    if not isinstance(text, list) or not isinstance(tables, list):
        raise TypeError("text と tables は配列である必要があります")
    if conditions:
        text = filter_text(text, conditions)
    else:
        text = list(text)
    if sort is not None:
        text = sort_text(text, sort)

    processed_tables = []
    for table in tables:
        if not isinstance(table, list):
            raise TypeError("tables の各要素は行の配列である必要があります")
        rows = _post_copy_table(table)
        if conditions:
            rows = filter_table(rows, column=column, conditions=conditions, header=header)
        if sort is not None:
            rows = sort_table(rows, column=column, mode=sort, header=header)
        processed_tables.append(rows)

    html_value = html if html is not None else payload.get("html")
    key = pattern_key if pattern_key is not None else payload.get("pattern_key")
    pattern = None
    if isinstance(html_value, str):
        pattern = pattern_for_html(html_value, key)
    elif html_value is not None:
        raise TypeError("html は文字列である必要があります")
    elif key not in (None, "", "auto"):
        found = _requested_pattern(key)
        pattern = {
            "pattern_key": found["key"],
            "selector": found["selector"],
            "label": found["label"],
            "matched_nodes": None,
        }

    return {"schema": POST_SCHEMA, "pattern": pattern, "text": text, "tables": processed_tables}


def parse_filter(spec: str) -> dict[str, str]:
    """``op=value`` を条件にする。value 側の ``=`` はそのまま残す。"""
    if not isinstance(spec, str) or "=" not in spec:
        raise ValueError(f"絞り込みは op=value です: {spec!r}")
    op, value = spec.split("=", 1)
    op = op.strip()
    if op not in _POST_FILTER_OPS:
        raise ValueError(f"未知の絞り込みです: {op!r}")
    return {"op": op, "value": value}


def _post_main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="queryu.py post", description="🧹 抽出結果の並べ替えとテキスト条件による絞り込み")
    ap.add_argument("--input", "-i", type=Path, required=True, help="text と tables を持つ JSON")
    ap.add_argument("--out", "-o", type=Path, help="書き出し先。省略時は標準出力")
    ap.add_argument("--sort", choices=sorted(_POST_SORT_MODES), help="alphabetical または numeric")
    ap.add_argument("--column", type=int, default=0, help="表を加工する列（0 始まり）")
    ap.add_argument("--header", action=argparse.BooleanOptionalAction, default=True, help="表の先頭行をヘッダとして残す")
    ap.add_argument("--filter", action="append", default=[], help="op=value。複数指定はすべて満たす行だけ残す")
    ap.add_argument("--casefold", action="store_true", help="絞り込みの比較で大文字小文字を畳む")
    ap.add_argument("--html", type=Path, help="パターン判定だけ BlueProbe に渡す HTML")
    ap.add_argument("--pattern", default=None, help="パターンキー。省略時、HTML があるときだけ自動判定")
    args = ap.parse_args(argv)

    if not args.input.is_file():
        ap.error(f"ファイルが存在しません: {args.input}")
    raw = args.input.read_text(encoding="utf-8")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        ap.error(f"JSON として読めません: {exc}")

    html = None
    if args.html is not None:
        if not args.html.is_file():
            ap.error(f"ファイルが存在しません: {args.html}")
        html = args.html.read_text(encoding="utf-8")
    try:
        conditions = [parse_filter(spec) for spec in args.filter]
        if args.casefold:
            conditions = [{**condition, "casefold": True} for condition in conditions]
        result = _post_process(
            payload, sort=args.sort, column=args.column, header=args.header,
            conditions=conditions, html=html, pattern_key=args.pattern,
        )
    except (ValueError, TypeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

    out_json = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(out_json, encoding="utf-8")
    else:
        print(out_json)
    return 0


def _blob_main(argv=None):
    """Small CLI around PoliteFetcher.get_bytes; no MIME guessing as HTML."""
    ap = argparse.ArgumentParser(prog="queryu blob",
                                 description="Fetch/cache original HTTPS bytes and export verified content")
    ap.add_argument("url", help="explicit HTTPS source (PDB/mmCIF or any other binary/text resource)")
    ap.add_argument("--key", required=True, help="stable cache key for this source")
    ap.add_argument("--group", default="raw", help="logical acquisition group")
    ap.add_argument("--cache", type=Path, required=True, help="QueRyu cache directory")
    ap.add_argument("--out", type=Path, required=True, help="output path; must not exist")
    ap.add_argument("--media-type", help="optional declared MIME; otherwise use response header")
    ap.add_argument("--max-bytes", type=int, default=8*1024*1024)
    ap.add_argument("--wait", type=wait_seconds, default=3.0)
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--live", action="store_true", help="conditional HTTP revalidation")
    args = ap.parse_args(argv)
    try:
        if args.out.exists() or args.out.is_symlink():
            raise FileExistsError("output already exists: "+str(args.out))
        if not args.key or not args.group:
            raise ValueError("cache key and group must be nonempty")
        cache = Cache(args.cache)
        fetcher = PoliteFetcher(cache, wait=args.wait, offline=args.offline)
        content = fetcher.get_bytes(args.key, args.url, args.group, live=args.live,
                                    max_bytes=args.max_bytes, media_type=args.media_type)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("xb") as handle:
            handle.write(content)
        latest = cache.latest()[args.key]
        print(json.dumps({"schema": "queryu-blob/1", "key": args.key, "source_url": args.url,
                          "sha256": latest["sha256"], "bytes": latest["bytes"],
                          "media_type": latest["media_type"], "cache_manifest": str(cache.manifest),
                          "output": str(args.out), "network_requests": fetcher.requests},
                         sort_keys=True, ensure_ascii=False))
    except (ValueError, OfflineMiss, HTTPStatusError, CacheIntegrityError,
            OSError, urllib.error.URLError) as error:
        print(f"queryu blob: {error}", file=sys.stderr)
        return 2
    return 0


# ──── tools: python queryu.py <tool> … / queryu.<tool>.…(…) ──────────────────────────────
share = SimpleNamespace(query=_share_query, export_bundle=export_bundle, import_bundle=import_bundle, iter_snapshots=iter_snapshots, aiter_snapshots=aiter_snapshots, fetch_many=fetch_many, verify_cache=verify_cache, main=_share_main)
post = SimpleNamespace(process=_post_process, pattern_for_html=pattern_for_html, sort_text=sort_text, filter_text=filter_text, sort_table=sort_table, filter_table=filter_table, parse_filter=parse_filter, main=_post_main)
blob = SimpleNamespace(fetch=PoliteFetcher.get_bytes, main=_blob_main)
archive = SimpleNamespace(pack=archive_pack, list=archive_list, get=archive_get, temporary=temporary_tar, main=_archive_main)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["emoji"]:
        # A deliberately opt-in specialist: no emoji logic or optional package in core.
        try:
            from queryulib.emoji import main as emoji_main
        except ModuleNotFoundError as exc:
            if exc.name not in {"queryulib", "queryulib.emoji"}:
                raise
            print("emoji requires queryulib.emoji from a QueRyu checkout; "
                  "canonical queryu.py alone provides cache, tar, share and post",
                  file=sys.stderr)
            return 2
        return emoji_main(argv[1:])
    tool = globals().get(argv[0]) if argv else None
    if isinstance(tool, SimpleNamespace):  # share / archive / post / blob
        return tool.main(argv[1:])
    ap = argparse.ArgumentParser(description="📥 取得元からページを集め、観測データセットを作る",
                                 epilog="🧰 tools: 🗃️ share · 📦 archive · 📦 blob · 🧹 post · 😀 emoji (requires queryulib)（python queryu.py <tool> --help）")
    ap.add_argument("--source", required=True, help="取得元の名前。html_source は BlueProbe 組み込み、ほかは <name>.py のモジュール")
    ap.add_argument("--years", required=True, help="例: 2012-2025")
    ap.add_argument("--cache", type=Path, default=None,
                    help="生ページのキャッシュ。省略時は取ったページをこの実行の中だけで使い、何も書かない")
    ap.add_argument("--out", type=Path, default=None, help="観測データセット。--plan では使わない")
    ap.add_argument("--wait", type=wait_seconds, default=3.0, help="リクエスト間隔（0以上の有限の秒数）")
    ap.add_argument("--offline", action="store_true", help="キャッシュだけで作る。ネットワークに出ない")
    ap.add_argument("--today", default=None, help="未来の月の判定に使う日付（YYYY-MM-DD）。省略すると実行日")
    ap.add_argument("--month-key", default=None,
                    help="月のページの key。YYYY_MM のような見本（引用符なしで書ける）か、名前付きの year・month を持つ正規表現。"
                         "省略時は未来の月を分けない")
    ap.add_argument("--frozen", type=Path, default=None, help="手動の凍結リスト JSON。省略時は queryu/frozen_seasons.json")
    ap.add_argument("--freeze", action="append", default=[], type=int, help="この年を凍結リストに足す。--plan では書き出さない")
    ap.add_argument("--plan", action="store_true", help="取得せず、キャッシュ済み・条件付きGET・新規の件数と待ち時間の見積もりを出す")
    args = ap.parse_args(argv)
    if args.offline and args.cache is None:
        ap.error("--offline は --cache と使う（読むキャッシュがない）")
    if not args.plan and args.out is None:
        ap.error("--out が要る")

    try:
        from blueprobe import NORMALIZATION, load_source
    except ModuleNotFoundError as exc:
        if exc.name != "blueprobe":
            raise
        ap.exit(2, "BlueProbe が必要です。Aoi では python aoi.py queryu …（aoi.py が場所を入れる）、単独では BlueProbe の checkout を PYTHONPATH に渡してください。\n")

    source = load_source(args.source)
    years = _years(args.years)
    if not years:
        ap.error("--years の終了年は開始年以上にする")
    today = parse_today(args.today)
    try:
        month_key = month_key_pattern(args.month_key)
    except (re.error, ValueError) as exc:
        ap.error(f"--month-key: {exc}")
    frozen_path = args.frozen or DEFAULT_FROZEN
    try:
        validate_frozen(args.freeze)
        frozen = load_frozen(frozen_path)
    except ValueError as exc:
        ap.error(str(exc))
    frozen |= set(args.freeze)
    if args.freeze and not args.plan:
        save_frozen(frozen_path, frozen)
    live = live_groups(years, today, frozen)
    pages, future = split_future_months(source.pages(years), today, month_key)
    if args.plan:
        cache = Cache(args.cache) if args.cache is not None else None
        print(format_plan(acquisition_plan(pages, cache, live=live, wait=args.wait,
                                           today=today, frozen=frozen, future=future, offline=args.offline)))
        return 0
    fetcher = PoliteFetcher(Cache(args.cache) if args.cache is not None else None, args.wait, offline=args.offline)
    groups = build(source, pages, fetcher, live)

    records, counts, unknown = [], {}, 0
    for g, r in sorted(groups.items()):
        parts = [f"records={len(r['records'])}", *(f"{k}={v}" for k, v in sorted(r["counts"].items())),
                 f"unknown={len(r['unknown'])}"]
        print(f"{g}: " + " ".join(parts))
        records += r["records"]
        for k, v in r["counts"].items():
            counts[k] = counts.get(k, 0) + v
        unknown += len(r["unknown"])
    print(f"HTTP requests: {fetcher.requests}")
    if hasattr(source, "check"):
        for row in source.check(records):
            print(row["text"])

    # 指定した年はキャッシュからすべて作り直している。範囲を記録から言えない取得元なら、ファイル全体を作り直す
    scope = {str(y) for y in years}
    rebuilt = (lambda r: source.group(r) in scope) if hasattr(source, "group") else (lambda r: True)
    write_dataset(args.out, records, {
        "source": args.source, "scope": {"years": [years[0], years[-1]]},
        "source_code_sha256": hashlib.sha256(Path(source.__file__).read_bytes()).hexdigest(),
        "normalization": NORMALIZATION, "dropped": counts, "unknown": unknown,
        "cache_manifest": str(args.cache / "manifest.jsonl") if args.cache is not None else None,
    }, rebuilt=rebuilt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
