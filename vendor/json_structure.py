"""Strict JSON values, streaming JSON Lines and TOON originals for document and data readers."""
import _imp, contextlib, hashlib, importlib.util, json, math, re, sys
from pathlib import Path

__all__ = ["dump_toon", "fix_toon", "iter_jsonl", "parse_json", "parse_json_or_toon", "parse_toon",
           "project_typed_json", "restore_typed_json", "typed_json_text", "verify_projected_json"]


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key: " + key)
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


def _numbers(preserve_numbers):
    """The number hooks both readers share: Python integers and finite floats, or each number as (token,)."""
    if preserve_numbers:
        return {"parse_int": _number_token, "parse_float": _number_token}
    return {"parse_int": int, "parse_float": _finite_float}


def _text(source, kind, *mode):
    """One document as text: str, or UTF-8 bytes; a reader's number mode (passed through, even None) must be a boolean."""
    if not isinstance(source, (str, bytes)) or any(type(flag) is not bool for flag in mode):
        raise ValueError(f"expected {kind} text or UTF-8 bytes" + (" and a boolean number mode" if mode else ""))
    return source.decode("utf-8") if isinstance(source, bytes) else source


@contextlib.contextmanager
def _limits(kind):
    """Lone surrogates and nesting deeper than the walkers go are ValueError, named for the format."""
    try:
        yield
    except UnicodeEncodeError as exc:
        raise ValueError(f"unpaired surrogate in {kind} string") from exc
    except RecursionError as exc:
        raise ValueError(f"{kind} nesting limit exceeded") from exc


def _check_model(value, *, tokens=False, depth=0):
    """The JSON data model only (numbers as (token,) too when tokens): what is written reads back as the same value.

    Strings and keys must encode as UTF-8 (no lone surrogates); nesting deeper than 1000 is a RecursionError.
    """
    if depth > 1000:
        raise RecursionError
    if type(value) is dict:
        for key, item in value.items():
            if type(key) is not str:
                raise ValueError("TOON object keys must be strings")
            key.encode("utf-8")
            _check_model(item, tokens=tokens, depth=depth + 1)
    elif type(value) is list:
        for item in value:
            _check_model(item, tokens=tokens, depth=depth + 1)
    elif type(value) is str:
        value.encode("utf-8")
    elif type(value) is float:
        if not math.isfinite(value):
            raise ValueError("non-finite TOON number")
    elif value is not None and type(value) not in (bool, int) and not (tokens and type(value) is tuple):
        raise ValueError(f"not a JSON value: {type(value).__name__}")


def parse_json(source, *, preserve_numbers=False):
    """Read one UTF-8 value. By default return Python integers and finite floats.

    For lossless interchange, preserve_numbers returns each number as (token,).
    Callers own input size limits, accepted root types and domain validation.
    """
    text = _text(source, "JSON", preserve_numbers)
    with _limits("JSON"):
        value = json.loads(text, object_pairs_hook=_unique, parse_constant=_nonfinite, **_numbers(preserve_numbers))
        # The stdlib accepts lone surrogates in both escaped and literal strings.
        _check_model(value, tokens=preserve_numbers)
    return value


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
def _same_toon_source(module, package):
    """Allow a single already-imported codec only when its complete source is identical.

    Independent fixed-SHA consumers can ship the exact same codec at different
    checkout paths (for example DRAW and NagoyAction in Aoi). Do not load two
    copies or accept a mixed package. Skip byte comparisons for one consumer, not origin checks.
    """
    try:
        loaded = Path(module.__file__).resolve()
        expected = package.resolve()
        if loaded.name != "__init__.py" or [Path(p).resolve() for p in module.__path__] != [loaded.parent]:
            return False
        actual = {p.name: p for p in loaded.parent.glob("*.py")}
        if loaded != expected:
            wanted = {p.name: p for p in expected.parent.glob("*.py")}
            if wanted.keys() != actual.keys() or any(actual[name].read_bytes() != path.read_bytes() for name, path in wanted.items()):
                return False
        # The source comparison alone cannot detect a submodule imported from
        # another checkout. Verify the origin of every loaded child as well.
        for name, child in tuple(sys.modules.items()):
            if name.startswith("toon_format."):
                source = actual.get(name.removeprefix("toon_format.") + ".py")
                if source is None or Path(child.__file__).resolve() != source.resolve():
                    return False
        return True
    except (AttributeError, OSError, TypeError, ValueError):
        return False


def _toon():
    here = Path(__file__).resolve().parents[1]
    package = next((path for path in (here / "vendor/toon_format/__init__.py", here / "toon_format/__init__.py")
                    if path.is_file()), None)
    if package is None:
        raise FileNotFoundError("pinned TOON codec is missing")
    # Independent fixed-source consumers may load this module under distinct
    # names. Use the interpreter's reentrant import lock, not a per-copy lock,
    # so none can return the package while a sibling is initializing it.
    _imp.acquire_lock()
    try:
        module = sys.modules.get("toon_format")
        if module is not None:
            if not _same_toon_source(module, package):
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
    finally:
        _imp.release_lock()


def parse_toon(source, *, preserve_numbers=False):
    """Read one UTF-8 TOON document (strict: declared lengths, unique keys, even indentation).

    Numbers follow parse_json: Python integers and finite floats, or each number as (token,) with preserve_numbers.
    Errors are ValueError and name the line. Callers own size limits and schemas, as with parse_json.
    """
    text = _text(source, "TOON", preserve_numbers)
    with _limits("TOON"):
        value = _toon().loads(text, strict=True, **_numbers(preserve_numbers))
        _check_model(value, tokens=preserve_numbers)
    return value


def parse_json_or_toon(source, *, preserve_numbers=False):
    """Read one value written as either JSON or TOON, for inputs that take both (a file, stdin or a fence).

    A document that opens with { is JSON only, and one that opens with a declared length ([3]: ...) is TOON only;
    anything else is read as JSON first and as TOON when it is not JSON. Errors are ValueError, as in the two readers.
    """
    text = _text(source, "JSON or TOON", preserve_numbers).removeprefix("\ufeff")
    stripped = text.lstrip(" \t\r\n")
    # 📜 A TOON root array opens with its declared length, e.g. "[3]: a,b,c" or "[2]{id,name}:", never a JSON value.
    if re.match(r"\[\d+[\t|]?\](\{[^}\n]*\})?:", stripped):
        return parse_toon(text, preserve_numbers=preserve_numbers)
    if stripped.startswith(("{", "[")):
        return parse_json(text, preserve_numbers=preserve_numbers)
    try:
        return parse_json(text, preserve_numbers=preserve_numbers)
    except ValueError:
        return parse_toon(text, preserve_numbers=preserve_numbers)


def dump_toon(value, *, delimiter=",", list_over=None, require_native_types=False):
    """Write one JSON value as a TOON document, refusing anything that would not read back as the same value.

    delimiter ("," "\\t" or "|") separates array items and table cells; a tab is the most compact for tables of
    numbers and plain words, and the reader takes any of them from the document's own headers.
    list_over (characters, default None = the codec's own forms, byte for byte) writes an inline array or a table
    whose header or row line would be longer than that as a list instead: one "- " item per line, so long text
    stays readable and diffs line by line (0 lists every non-empty array and table).

    The canonical codec may write an integral float as an integer token. By default
    the writer retains the canonical numeric-value contract and its existing bytes.
    require_native_types=True also requires identical Python types, object order
    and float bits (including signed zero). It refuses lossy native TOON; use
    project_typed_json(source) for exact JSON number tokens and typed restoration.
    This option does not preserve the spelling of numbers already parsed to float.
    """
    if delimiter not in (",", "\t", "|"):
        raise ValueError("TOON delimiter must be a comma, a tab or a pipe")
    if list_over is not None and (type(list_over) is not int or list_over < 0):
        raise ValueError("list_over must be None or a character count of 0 or more")
    if type(require_native_types) is not bool:
        raise ValueError("require_native_types must be a boolean")
    with _limits("TOON"):
        _check_model(value)
        if list_over is None:
            text = _toon().dumps(value, delimiter=delimiter)
        else:
            encoder = _list_form_encoder()(2, delimiter)
            encoder.limit = list_over
            encoder.root(value)
            text = "\n".join(encoder.lines)
        restored = parse_toon(text)
        if restored != value:
            raise ValueError("value does not round-trip through TOON")
        if require_native_types and not _same_native_model(value, restored):
            raise ValueError("native types do not round-trip through TOON; use project_typed_json for JSON source")
    return text if text.endswith("\n") or not text else text + "\n"


def _list_form_encoder():
    """The pinned codec's encoder, with inline arrays and tables over ``limit`` characters a line written as lists.

    Both forms are the codec's own (§9.2 list items, plain object fields), so the pinned decoder reads them back.
    """
    base = sys.modules[_toon().__name__ + "._encoder"]

    class ListForm(base._Encoder):
        def _over(self, start):
            if any(len(line) > self.limit for line in self.lines[start:]):
                del self.lines[start:]
                return True
            return False

        def array(self, prefix, array, depth, *, tabular):
            start = len(self.lines)
            super().array(prefix, array, depth, tabular=tabular)
            compact = all(map(base._is_primitive, array)) or (tabular and base._shape(array) is not None)
            if compact and self._over(start):
                self.emit(depth, f"{prefix}[{len(array)}{self.symbol}]:")
                for element in array:
                    self.item(element, depth + 1)

        def keyed(self, key, obj, shape, depth):
            start = len(self.lines)
            super().keyed(key, obj, shape, depth)
            if self._over(start):
                if key:
                    self.emit(depth, key + ":")
                self.fields(obj, depth + 1 if key else depth)

    return ListForm


def fix_toon(source):
    """🔧 Repair the TOON slips that have only one meaning, and say where; refuse the rest with the line and a hint.

    Returns (text, notes). A document that already reads is returned unchanged (quotes a value does not need are
    fine as they are); notes then only point at look-alikes that read as plain text (full-width colons and quotes,
    'single quotes'). Repaired: a declared length [N] that differs from the items written, a value wrapped in
    doubled quotes (""Ada"" → "Ada"), a quote left open at the end of a line with no delimiter after it, and a
    full-width colon on an object line that has no other colon (name：Ada → name: Ada).
    Anything else (cell counts, indentation, duplicate keys) stays an error. The result reads with parse_toon.
    """
    lines, notes = _text(source, "TOON").split("\n"), []
    for _ in range(len(lines) + 8):
        try:
            parse_toon("\n".join(lines))
            break
        except ValueError as exc:
            number, msg = getattr(exc, "line", None), getattr(exc, "msg", str(exc))
            row = lines[number - 1] if number and number <= len(lines) else None
            fixed = None if row is None else _toon_fix_line(row, msg)
            if fixed is None:
                hint = next((tip for key, tip in (("values but found", " (hint: give each row as many cells as the header names)"),
                                                  ("Indentation", " (hint: indent by 2 spaces per level)"),
                                                  ("Duplicate", " (hint: each key once per object)"),
                                                  ("Unterminated", " (hint: close the quote where the value ends)"),
                                                  ("closing quote", " (hint: one pair of quotes around the whole value)"))
                             if key in msg), "")
                raise ValueError(f"{exc}{hint}") from None
            notes.append(f"line {number}: {row.strip()} → {fixed.strip()}")
            lines[number - 1] = fixed
    else:
        raise ValueError("TOON could not be repaired")
    for number, row in enumerate(lines, 1):
        body = row.strip()
        if ("：" in body and ":" not in body) or any(mark in body for mark in "“”＂") or re.search(r":\s+'.*'$", body):
            notes.append(f"line {number}: {body} reads as plain text; ASCII : and \" mark keys and quotes")
    return "\n".join(lines), notes


def _toon_fix_line(row, msg):
    # One meaning only: [N] follows the items written, doubled quotes collapse, and an open quote closes at the
    # line's end when nothing after it could be the next cell.
    found = re.fullmatch(r"Declared length (\d+) but found (\d+)", msg)
    if found:
        fixed = re.sub(r"\[" + found[1] + r"([\t|]?\])", "[" + found[2] + r"\1", row, count=1)
        return fixed if fixed != row else None
    if "after closing quote" in msg:
        fixed = re.sub(r'""([^"]+)""', r'"\1"', row)
        return fixed if fixed != row else None
    if "Expected 'key: value'" in msg and "：" in row and ":" not in row:
        return re.sub(r"：[ \t]*", ": ", row, count=1)
    if "Unterminated string" in msg:
        head, quote, rest = row.rpartition('"')
        if quote and head.count('"') % 2 == 0 and not any(mark in rest for mark in ",\t|"):
            return row.removesuffix("\r") + '"' + ("\r" if row.endswith("\r") else "")
    return None


def _notes(notes):
    for note in notes:
        print("🔧 " + note, file=sys.stderr)


def _repairs(raw):
    """Whether fix_toon changes a document that does not read into one that does (the CLI's 🔧 hint)."""
    try:
        fixed = fix_toon(raw)[0]
        if fixed == raw.decode("utf-8"):
            return False
        parse_json_or_toon(fixed)
        return True
    except ValueError:
        return False


def _json_text(value):
    # (token,) numbers from preserve_numbers are written back with their own spelling.
    if type(value) is tuple:
        return value[0]
    if type(value) is dict:
        return "{" + ",".join(json.dumps(key, ensure_ascii=False) + ":" + _json_text(item) for key, item in value.items()) + "}"
    if type(value) is list:
        return "[" + ",".join(_json_text(item) for item in value) + "]"
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


# Canonical number tokens are semantically native; exact numeric spelling is separate.
_TYPED_JSON_SCHEMA = "ironmate-typed-json/1"


def _digest_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _same_native_model(left, right):
    if type(left) is not type(right):
        return False
    if type(left) is dict:
        return list(left) == list(right) and all(_same_native_model(left[k], right[k]) for k in left)
    if type(left) is list:
        return len(left) == len(right) and all(_same_native_model(a, b) for a, b in zip(left, right))
    if type(left) is float:
        return left.hex() == right.hex()
    return left == right


def project_typed_json(source):
    """Project one finite JSON value to native TOON data plus only changed number lexemes.

    The lexical digest binds normalized compact JSON with exact numeric tokens, key order,
    structure and strings. The source digest additionally binds the original UTF-8 bytes;
    an existing consumer formatter can verify byte identity with verify_projected_json().
    Canonical TOON may change integral float tokens to integers or erase the sign
    of negative zero; the number annotations restore the original types and tokens.
    Arbitrary source whitespace or string escape spelling is not duplicated in this schema.
    """
    source_text = _text(source, "JSON")
    original = parse_json(source_text, preserve_numbers=True)
    native = parse_json(source_text)  # finite numbers must be valid even in lexical mode
    encoded = dump_toon(native)
    canonical = parse_toon(encoded, preserve_numbers=True)
    value = parse_toon(encoded)
    annotations = []

    def visit(before, after, path):
        if type(before) is tuple:
            if type(after) is not tuple:
                raise ValueError("native number changed kind")
            if before != after:
                annotations.append({"path": list(path), "token": before[0]})
        elif type(before) is dict:
            if type(after) is not dict or list(before) != list(after):
                raise ValueError("native object changed keys or order")
            for key in before:
                visit(before[key], after[key], path + (key,))
        elif type(before) is list:
            if type(after) is not list or len(before) != len(after):
                raise ValueError("native array changed length")
            for index, item in enumerate(before):
                visit(item, after[index], path + (index,))
        elif type(before) is not type(after) or before != after:
            raise ValueError("native non-numeric value changed")

    with _limits("typed JSON"):
        visit(original, canonical, ())
        result = {"schema": _TYPED_JSON_SCHEMA, "value": value, "number_tokens": annotations,
                  "lexical_sha256": _digest_text(_json_text(original)),
                  "source_sha256": _digest_text(source_text)}
        restored = restore_typed_json(result, preserve_numbers=True)
        if restored != original:
            raise ValueError("typed JSON failed lexical round-trip")
        return result


def restore_typed_json(document, *, preserve_numbers=False):
    """Restore a typed JSON projection using its exact number-token annotations.

    With preserve_numbers=True return the same lexical tuple model as parse_json.
    Paths are arrays with string object keys and integer array indices; no inferred
    coercions, duplicate paths, non-numbers or value-changing annotations are accepted.
    """
    fields = {"schema", "value", "number_tokens", "lexical_sha256", "source_sha256"}
    if (type(preserve_numbers) is not bool or type(document) is not dict or set(document) != fields
            or document["schema"] != _TYPED_JSON_SCHEMA or type(document["number_tokens"]) is not list
            or any(type(document[k]) is not str or not re.fullmatch(r"[0-9a-f]{64}", document[k])
                   for k in ("lexical_sha256", "source_sha256"))):
        raise ValueError("invalid typed JSON projection")
    with _limits("typed JSON"):
        encoded = dump_toon(document["value"])
        if not _same_native_model(document["value"], parse_toon(encoded)):
            raise ValueError("typed JSON native value is not canonical")
        canonical = parse_toon(encoded, preserve_numbers=True)

        def number_count(node):
            if type(node) is tuple:
                return 1
            if type(node) is dict:
                return sum(number_count(item) for item in node.values())
            if type(node) is list:
                return sum(number_count(item) for item in node)
            return 0

        if len(document["number_tokens"]) > number_count(canonical):
            raise ValueError("too many number token annotations")
        annotations = {}
        token_cache = {}  # repeated exact spellings only within this restore
        for row in document["number_tokens"]:
            if (type(row) is not dict or set(row) != {"path", "token"} or type(row["path"]) is not list
                    or len(row["path"]) > 1000 or any(type(part) not in (str, int) or (type(part) is int and part < 0) for part in row["path"])
                    or type(row["token"]) is not str):
                raise ValueError("invalid number token annotation")
            path = tuple(row["path"])
            if path in annotations:
                raise ValueError("duplicate number token path")
            token = row["token"]
            if token not in token_cache:
                lexical = parse_json(token, preserve_numbers=True)
                native = parse_json(token)
                if lexical != (token,) or type(native) not in (int, float):
                    raise ValueError("annotation is not one exact finite number token")
                token_cache[token] = (lexical, parse_toon(dump_toon(native), preserve_numbers=True))
            annotations[path] = token_cache[token]

        # Walking canonical tokens once preserves order, verifies typed path components
        # and refuses unmatched/out-of-order annotations without a second data parser.
        used = []

        def restore(node, path):
            if path in annotations:
                token, expected = annotations[path]
                if type(node) is not tuple or node != expected or node == token:
                    raise ValueError("number token annotation changed value or is redundant")
                used.append(path)
                return token
            if type(node) is dict:
                return {key: restore(item, path + (key,)) for key, item in node.items()}
            if type(node) is list:
                return [restore(item, path + (index,)) for index, item in enumerate(node)]
            return node

        restored = restore(canonical, ())
        if used != list(annotations):
            raise ValueError("unmatched or unordered number token path")
        text = _json_text(restored)
        if _digest_text(text) != document["lexical_sha256"]:
            raise ValueError("typed JSON lexical digest mismatch")
        return restored if preserve_numbers else parse_json(text)


def typed_json_text(document):
    """Compact JSON text with the exact number lexemes (not source whitespace)."""
    return _json_text(restore_typed_json(document, preserve_numbers=True))


def verify_projected_json(document, source):
    """Verify an existing formatter's exact original bytes and lexical projection.

    No arbitrary whitespace reconstruction is guessed: the original source SHA-256
    must match the actual text the existing formatter produced. These digests check
    integrity against an expected source, not authentication of an untrusted document.
    """
    text = _text(source, "JSON")
    with _limits("typed JSON"):
        original = parse_json(text, preserve_numbers=True)
        if type(document) is not dict or _digest_text(text) != document.get("source_sha256"):
            raise ValueError("typed JSON source digest mismatch")
        if _json_text(original) != typed_json_text(document):
            raise ValueError("typed JSON source lexical value or order mismatch")
        return True
