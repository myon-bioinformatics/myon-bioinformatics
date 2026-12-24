"""Strict JSON values, streaming JSON Lines and TOON originals for document and data readers."""
import importlib.util, json, math, re, sys
from pathlib import Path

__all__ = ["dump_toon", "fix_toon", "iter_jsonl", "parse_json", "parse_json_or_toon", "parse_toon"]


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
def _same_toon_source(module, package):
    """Allow a single already-imported codec only when its complete source is identical.

    Independent fixed-SHA consumers can ship the exact same codec at different
    checkout paths (for example DRAW and NagoyAction in Aoi). Do not load two
    copies or accept a mixed package. Keep the path fast path for one consumer.
    """
    try:
        loaded = Path(module.__file__).resolve()
        expected = package.resolve()
        if loaded == expected:
            return True
        if loaded.name != "__init__.py" or [Path(p).resolve() for p in module.__path__] != [loaded.parent]:
            return False
        wanted = {p.name: p for p in expected.parent.glob("*.py")}
        actual = {p.name: p for p in loaded.parent.glob("*.py")}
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


def parse_toon(source, *, preserve_numbers=False):
    """Read one UTF-8 TOON document (strict: declared lengths, unique keys, even indentation).

    Numbers follow parse_json: Python integers and finite floats, or each number as (token,) with preserve_numbers.
    Errors are ValueError and name the line. Callers own size limits and schemas, as with parse_json.
    """
    if not isinstance(source, (str, bytes)) or type(preserve_numbers) is not bool:
        raise ValueError("expected TOON text or UTF-8 bytes and a boolean number mode")
    text = source.decode("utf-8") if isinstance(source, bytes) else source
    try:
        value = _toon().loads(text, strict=True, parse_int=_number_token if preserve_numbers else int,
                              parse_float=_number_token if preserve_numbers else _finite_float)
        if not preserve_numbers:
            _check_model(value)
        else:
            _check_strings(value)
        return value
    except UnicodeEncodeError as exc:
        raise ValueError("unpaired surrogate in TOON string") from exc
    except RecursionError as exc:
        raise ValueError("TOON nesting limit exceeded") from exc


def _toon_root_array(text):
    # 📜 A TOON root array opens with its declared length, e.g. "[3]: a,b,c" or "[2]{id,name}:", never a JSON value.
    return re.match(r"\[\d+[\t|]?\](\{[^}\n]*\})?:", text) is not None


def parse_json_or_toon(source, *, preserve_numbers=False):
    """Read one value written as either JSON or TOON, for inputs that take both (a file, stdin or a fence).

    A document that opens with { is JSON only, and one that opens with a declared length ([3]: ...) is TOON only;
    anything else is read as JSON first and as TOON when it is not JSON. Errors are ValueError, as in the two readers.
    """
    if not isinstance(source, (str, bytes)) or type(preserve_numbers) is not bool:
        raise ValueError("expected JSON or TOON text or UTF-8 bytes and a boolean number mode")
    text = source.decode("utf-8") if isinstance(source, bytes) else source
    text = text.removeprefix("\ufeff")
    stripped = text.lstrip(" \t\r\n")
    if stripped.startswith("{") or (stripped.startswith("[") and not _toon_root_array(stripped)):
        return parse_json(text, preserve_numbers=preserve_numbers)
    if _toon_root_array(stripped):
        return parse_toon(text, preserve_numbers=preserve_numbers)
    try:
        return parse_json(text, preserve_numbers=preserve_numbers)
    except ValueError:
        return parse_toon(text, preserve_numbers=preserve_numbers)


def dump_toon(value, *, delimiter=","):
    """Write one JSON value as a TOON document, refusing anything that would not read back as the same value.

    delimiter ("," "\\t" or "|") separates array items and table cells; a tab is the most compact for tables of
    numbers and plain words, and the reader takes any of them from the document's own headers.
    """
    if delimiter not in (",", "\t", "|"):
        raise ValueError("TOON delimiter must be a comma, a tab or a pipe")
    try:
        _check_model(value)
        text = _toon().dumps(value, delimiter=delimiter)
        if parse_toon(text) != value:
            raise ValueError("value does not round-trip through TOON")
    except UnicodeEncodeError as exc:
        raise ValueError("unpaired surrogate in TOON string") from exc
    except RecursionError as exc:
        raise ValueError("TOON nesting limit exceeded") from exc
    return text if text.endswith("\n") or not text else text + "\n"


def fix_toon(source):
    """🔧 Repair the TOON slips that have only one meaning, and say where; refuse the rest with the line and a hint.

    Returns (text, notes). A document that already reads is returned unchanged (quotes a value does not need are
    fine as they are); notes then only point at look-alikes that read as plain text (full-width colons and quotes,
    'single quotes'). Repaired: a declared length [N] that differs from the items written, a value wrapped in
    doubled quotes (""Ada"" → "Ada"), a quote left open at the end of a line with no delimiter after it, and a
    full-width colon on an object line that has no other colon (name：Ada → name: Ada).
    Anything else (cell counts, indentation, duplicate keys) stays an error. The result reads with parse_toon.
    """
    if not isinstance(source, (str, bytes)):
        raise ValueError("expected TOON text or UTF-8 bytes")
    text = source.decode("utf-8") if isinstance(source, bytes) else source
    lines, notes = text.split("\n"), []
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


def main(argv=None):
    """📜 ironmate.py toon: convert between JSON and TOON, or check that a document reads, from a file or stdin."""
    from ironlib.ironmate_cli import ToolParser, guard
    from ironlib.xml_structure import MAX_JSON_BYTES

    parser = ToolParser(prog="ironmate.py toon", tool="ironmate.py toon", description=main.__doc__)
    parser.add_argument("mode", choices=("from-json", "to-json", "check"),
                        help="from-json: JSON → TOON; to-json: JSON or TOON → JSON; check: read JSON or TOON and report its shape")
    parser.add_argument("source", help="input file or - for stdin")
    parser.add_argument("--delimiter", choices=("comma", "tab", "pipe"), default="comma",
                        help="from-json: item and table-cell separator (default: %(default)s)")
    parser.add_argument("--fix", action="store_true",
                        help="check: 🔧 write the repaired TOON (one-meaning slips only) and list each change on stderr")
    parser.add_argument("--keep-numbers", action="store_true",
                        help="to-json: write every number exactly as the source spelled it")
    parser.add_argument("-o", "--output", type=Path)
    parser.add_json_flag()
    args = parser.parse_args(argv)

    def work():
        if args.source == "-":
            raw = sys.stdin.buffer.read(MAX_JSON_BYTES + 1)
        else:
            with open(args.source, "rb") as stream:
                raw = stream.read(MAX_JSON_BYTES + 1)
        if len(raw) > MAX_JSON_BYTES:
            raise ValueError("input size limit exceeded")
        if args.fix:
            if args.mode != "check":
                raise ValueError("--fix applies to check only")
            fixed, notes = fix_toon(raw)
            # A JSON-looking original must still pass the mixed reader's strict
            # JSON-only boundary; the TOON parser alone can accept it as text.
            parse_json_or_toon(fixed)
            for note in notes:
                print("🔧 " + note, file=sys.stderr)
            result = fixed if fixed.endswith("\n") else fixed + "\n"
        elif args.mode == "from-json":
            result = dump_toon(parse_json(raw), delimiter={"comma": ",", "tab": "\t", "pipe": "|"}[args.delimiter])
        else:
            try:
                value = parse_json_or_toon(raw, preserve_numbers=args.keep_numbers and args.mode == "to-json")
            except ValueError as exc:
                try:
                    fixed, _notes = fix_toon(raw)
                    if fixed == raw.decode("utf-8"):
                        raise exc
                    parse_json_or_toon(fixed)
                except ValueError:
                    raise exc from None
                raise ValueError(f"{exc} (🔧 check --fix can repair it)") from None
            if args.mode == "check":
                try:
                    notes = fix_toon(raw)[1]
                except ValueError:  # valid JSON that is not TOON has no TOON look-alikes to point at
                    notes = ()
                for note in notes:
                    print("🔧 " + note, file=sys.stderr)
            if args.mode == "to-json":
                result = _json_text(value) + "\n"
            else:
                kind = type(value).__name__.replace("dict", "object").replace("list", "array")
                size = len(value) if isinstance(value, (dict, list)) else 1
                result = json.dumps({"ok": True, "root": kind, "items": size}, ensure_ascii=False) + "\n"
        data = result.encode("utf-8")
        if len(data) > MAX_JSON_BYTES:
            raise ValueError("output size limit exceeded")
        if args.output is None:
            sys.stdout.buffer.write(data)
        else:
            with args.output.open("xb") as stream:
                stream.write(data)
        return 0

    return guard("ironmate.py toon", work, json_mode=args.json)


def _json_text(value):
    # (token,) numbers from preserve_numbers are written back with their own spelling.
    if type(value) is tuple:
        return value[0]
    if type(value) is dict:
        return "{" + ",".join(json.dumps(key, ensure_ascii=False) + ":" + _json_text(item) for key, item in value.items()) + "}"
    if type(value) is list:
        return "[" + ",".join(_json_text(item) for item in value) + "]"
    return json.dumps(value, ensure_ascii=False, allow_nan=False)
