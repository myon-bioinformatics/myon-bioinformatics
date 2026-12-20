"""Strict JSON values, streaming JSON Lines and TOON originals for document and data readers."""
import importlib.util, json, math, sys
from pathlib import Path

__all__ = ["dump_toon", "iter_jsonl", "parse_json", "parse_toon"]


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _nonfinite(token):
    raise ValueError("non-finite JSON number: " + token)


def _finite_float(token):
    value = float(token)
    if not math.isfinite(value):
        _nonfinite(token)
    return value


def _number_token(token):
    # JSON arrays decode to lists. A singleton tuple preserves a number's spelling.
    return (token,)


def _check_strings(value):
    if isinstance(value, str):
        value.encode("utf-8")
    elif isinstance(value, dict):
        for key, item in value.items():
            key.encode("utf-8")
            _check_strings(item)
    elif isinstance(value, list):
        for item in value:
            _check_strings(item)


def parse_json(source, *, preserve_numbers=False):
    """Read one UTF-8 value. By default return Python integers and finite floats.

    For lossless interchange, preserve_numbers returns each number as (token,).
    Callers own input size limits, accepted root types and domain validation.
    """
    if not isinstance(source, (str, bytes)) or type(preserve_numbers) is not bool:
        raise ValueError("expected JSON text or UTF-8 bytes and a boolean number mode")
    text = source.decode("utf-8") if isinstance(source, bytes) else source
    try:
        value = json.loads(text, object_pairs_hook=_unique, parse_constant=_nonfinite,
                           parse_int=_number_token if preserve_numbers else int,
                           parse_float=_number_token if preserve_numbers else _finite_float)
        # The stdlib accepts lone surrogates in both escaped and literal strings.
        _check_strings(value)
        return value
    except UnicodeEncodeError as exc:
        raise ValueError("unpaired surrogate in JSON string") from exc
    except RecursionError as exc:
        raise ValueError("JSON nesting limit exceeded") from exc


def iter_jsonl(lines, *, skip_blank=False, preserve_numbers=False):
    """Yield one JSON value per physical line of a binary or text stream.

    Blank lines are invalid by default. Diagnostics count skipped lines too.
    Use a file iterator to keep Unicode line separators inside strings intact.
    """
    if isinstance(lines, (str, bytes, bytearray)) or type(skip_blank) is not bool or type(preserve_numbers) is not bool:
        raise ValueError("expected an iterable of JSON lines and boolean options")
    for number, line in enumerate(lines, 1):
        try:
            if isinstance(line, bytes):
                line = line.decode("utf-8")
            if not isinstance(line, str) or "\n" in line.removesuffix("\n"):
                raise ValueError("expected a single physical JSON line")
            if not line.strip(" \t\r\n"):
                if skip_blank:
                    continue
                raise ValueError("empty JSON record")
            value = parse_json(line, preserve_numbers=preserve_numbers)
        except ValueError as exc:
            raise ValueError(f"JSONL line {number}: {exc}") from exc
        yield value


# 📜 TOON: the JSON data model written for people and studios (``toon-format/toon-python``, pinned in vendor.lock.json).
# A studio original is one TOON document; parse_toon and dump_toon are its only reader and writer, so every
# consumer reads the same grammar. Found beside this file's package either way it is laid out: ``vendor/toon_format``
# from Ironmate's root, ``toon_format`` beside a vendored ``ironlib``.
def _toon():
    here = Path(__file__).resolve().parents[1]
    package = next((path for path in (here / "vendor/toon_format/__init__.py", here / "toon_format/__init__.py")
                    if path.is_file()), None)
    if package is None:
        raise FileNotFoundError("pinned TOON codec is missing")
    module = sys.modules.get("toon_format")
    if module is not None:
        if Path(module.__file__).resolve() != package.resolve():
            raise RuntimeError("unexpected TOON codec")
        return module
    spec = importlib.util.spec_from_file_location("toon_format", package, submodule_search_locations=[str(package.parent)])
    module = importlib.util.module_from_spec(spec)
    sys.modules["toon_format"] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop("toon_format", None)
        raise
    return module


def _check_model(value, depth=0):
    """The JSON data model only: what dump_toon writes is what parse_toon reads back."""
    if depth > 1000:
        raise ValueError("TOON nesting limit exceeded")
    if type(value) is dict:
        for key, item in value.items():
            if type(key) is not str:
                raise ValueError("TOON object keys must be strings")
            key.encode("utf-8")
            _check_model(item, depth + 1)
    elif type(value) is list:
        for item in value:
            _check_model(item, depth + 1)
    elif type(value) is str:
        value.encode("utf-8")
    elif type(value) is float:
        if not math.isfinite(value):
            raise ValueError("non-finite TOON number")
    elif value is not None and type(value) not in (bool, int):
        raise ValueError(f"not a JSON value: {type(value).__name__}")


def parse_toon(source):
    """Read one UTF-8 TOON document (strict: declared lengths, unique keys, even indentation).

    Errors are ValueError and name the line. Callers own size limits and schemas, as with parse_json.
    """
    if not isinstance(source, (str, bytes)):
        raise ValueError("expected TOON text or UTF-8 bytes")
    text = source.decode("utf-8") if isinstance(source, bytes) else source
    try:
        value = _toon().loads(text, strict=True)
        _check_model(value)
        return value
    except UnicodeEncodeError as exc:
        raise ValueError("unpaired surrogate in TOON string") from exc
    except RecursionError as exc:
        raise ValueError("TOON nesting limit exceeded") from exc


def dump_toon(value):
    """Write one JSON value as a TOON document, refusing anything that would not read back as the same value."""
    try:
        _check_model(value)
        text = _toon().dumps(value)
        if parse_toon(text) != value:
            raise ValueError("value does not round-trip through TOON")
    except UnicodeEncodeError as exc:
        raise ValueError("unpaired surrogate in TOON string") from exc
    except RecursionError as exc:
        raise ValueError("TOON nesting limit exceeded") from exc
    return text if text.endswith("\n") or not text else text + "\n"
