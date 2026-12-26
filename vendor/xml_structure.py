"""Bounded, namespace-preserving XML structure interchange (not RDF semantics).

The JSON tree preserves qualified names, namespace declarations, attributes,
ordered children and mixed text, as JSON (to-json) or as a TOON original (to-toon).
It is not a byte-preserving XML archive.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from collections import Counter
from contextlib import ExitStack, contextmanager
from copy import copy
from io import BytesIO
from pathlib import Path
from xml.dom import Node, minidom
from xml.parsers import expat
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZipFile

SCHEMA = "ironmate-xml-structure/1"
MAX_XML_BYTES = 32 * 1024 * 1024
MAX_JSON_BYTES = 8 * MAX_XML_BYTES
MAX_DEPTH = 256
MAX_NODES = 250_000
MAX_IMPORT_SOURCES = 8


def _positive_xml_limit(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(name + " must be a positive integer")


def _xml_parser(raw, *, max_bytes=MAX_XML_BYTES, external_doctype=None, separator=" "):
    """Shared UTF-8 XML safety policy for native parsing and read-only observations."""
    _positive_xml_limit(max_bytes, "max_bytes")
    if type(raw) is not bytes or len(raw) > min(max_bytes, MAX_XML_BYTES):
        raise ValueError("XML requires bytes within the size limit")
    raw.decode("utf-8")
    if b"\x00" in raw:
        raise ValueError("XML requires UTF-8 without NUL bytes")
    parser = expat.ParserCreate(namespace_separator=separator)

    def declaration(version, encoding, standalone):
        if version != "1.0" or (encoding and encoding.lower() not in ("utf-8", "utf8")):
            raise ValueError("only XML 1.0 / UTF-8 is supported")

    def reject(*args):
        raise ValueError("DTD and entity declarations are unsupported")

    def doctype(name, system_id, public_id, has_internal_subset):
        # Format-specific opt-in: tolerate an inert external declaration only.
        # Never read the referenced resource or permit an internal subset.
        if name != external_doctype or not system_id or has_internal_subset:
            reject()

    parser.XmlDeclHandler = declaration
    parser.StartDoctypeDeclHandler = doctype
    parser.EntityDeclHandler = reject
    parser.ExternalEntityRefHandler = reject
    parser.SkippedEntityHandler = reject
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    return parser


def _validate_xml(raw, *, external_doctype=None, target=None,
                  max_bytes=MAX_XML_BYTES, max_depth=MAX_DEPTH, max_nodes=MAX_NODES):
    # The existing safety handlers also feed an optional native tree builder.
    for name, limit in (("max_depth", max_depth), ("max_nodes", max_nodes)):
        _positive_xml_limit(limit, name)
    max_depth = min(max_depth, MAX_DEPTH)
    max_nodes = min(max_nodes, MAX_NODES)
    parser = _xml_parser(raw, max_bytes=max_bytes, external_doctype=external_doctype)
    depth = nodes = 0

    def count(*args):
        nonlocal nodes
        nodes += 1
        if nodes > max_nodes:
            raise ValueError("XML node limit exceeded")

    def qualified(name):
        if " " not in name:
            return name
        uri, local = name.split(" ", 1)
        return "{" + uri + "}" + local

    def namespace(prefix, uri):
        # Preserve ElementTree's rejection of its own expanded-name separator,
        # even for unused namespaces. The original Expat preflight already
        # rejects a space in a namespace URI.
        if uri and "}" in uri:
            raise ValueError("invalid XML element tree")

    def start(name, attrs):
        nonlocal depth
        depth += 1
        if depth > max_depth:
            raise ValueError("XML nesting limit exceeded")
        count()
        if target is not None:
            target.start(qualified(name), {qualified(key): value for key, value in attrs.items()})

    def end(name):
        nonlocal depth
        depth -= 1
        if target is not None:
            target.end(qualified(name))

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CommentHandler = count
    parser.ProcessingInstructionHandler = count
    if target is not None:
        parser.StartNamespaceDeclHandler = namespace
        parser.CharacterDataHandler = target.data
    try:
        parser.Parse(raw, True)
    except expat.ExpatError as exc:
        raise ValueError("invalid XML") from exc
    if target is not None:
        return target.close()


# Read-only structural observation transferred from xprobe c88b704d9614bba887c36736419cdb108cd9a721.
def xml_inventory(raw, *, max_bytes=MAX_XML_BYTES, max_depth=MAX_DEPTH, max_nodes=MAX_NODES):
    """Inspect UTF-8 XML 1.0 in one bounded pass, without a DOM or value report.

    Counts use expanded QNames; namespace declarations are separate. Nonempty
    contiguous text and CDATA runs are counted across parser callbacks.
    DTDs and custom entities are rejected before their contents are processed.
    """
    for name, limit in (("max_bytes", max_bytes), ("max_depth", max_depth),
                        ("max_nodes", max_nodes)):
        _positive_xml_limit(limit, name)
    max_depth = min(max_depth, MAX_DEPTH)
    max_nodes = min(max_nodes, MAX_NODES)
    separator = "\x1f"
    parser = _xml_parser(raw, max_bytes=max_bytes, separator=separator)
    elements, attributes, kinds = Counter(), Counter(), Counter()
    namespaces = set()
    stack = []
    root = None
    nodes = mixed = 0
    active = None
    cdata = False

    def qualified(name):
        if separator not in name:
            return name
        uri, local = name.split(separator, 1)
        return "{" + uri + "}" + local

    def count(kind):
        nonlocal nodes
        nodes += 1
        if nodes > max_nodes:
            raise ValueError("XML node limit exceeded")
        kinds[kind] += 1

    def boundary():
        nonlocal active
        active = None

    def namespace(prefix, uri):
        namespaces.add(("xmlns:" + prefix if prefix else "xmlns", uri or ""))

    def start(name, attrs):
        nonlocal root
        boundary()
        if len(stack) >= max_depth:
            raise ValueError("XML nesting limit exceeded")
        count("element")
        qname = qualified(name)
        if root is None:
            root = qname
        if stack:
            stack[-1][0] = True
        stack.append([False, False])
        elements[qname] += 1
        attributes.update(qualified(key) for key in attrs)

    def end(name):
        nonlocal mixed
        boundary()
        has_child, has_text = stack.pop()
        mixed += has_child and has_text

    def text(data):
        nonlocal active
        if not stack or not data:
            return
        kind = "cdata" if cdata else "text"
        if active != kind:
            count(kind)
            active = kind
        if data.strip():
            stack[-1][1] = True

    def begin_cdata():
        nonlocal cdata
        boundary()
        cdata = True

    def end_cdata():
        nonlocal cdata
        boundary()
        cdata = False

    def other(kind):
        def event(*args):
            boundary()
            count(kind)
        return event

    parser.StartNamespaceDeclHandler = namespace
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = text
    parser.StartCdataSectionHandler = begin_cdata
    parser.EndCdataSectionHandler = end_cdata
    parser.CommentHandler = other("comment")
    parser.ProcessingInstructionHandler = other("pi")
    try:
        parser.Parse(raw, True)
    except expat.ExpatError as exc:
        raise ValueError("invalid XML") from exc
    return {"root": root, "bytes": len(raw),
            "elements": dict(sorted(elements.items())),
            "attributes": dict(sorted(attributes.items())),
            "namespaces": [{"name": name, "uri": uri} for name, uri in sorted(namespaces)],
            "text_nodes": kinds["text"], "cdata_nodes": kinds["cdata"],
            "comments": kinds["comment"], "processing_instructions": kinds["pi"],
            "mixed_content_elements": mixed}


def parse_xml_element(raw, *, external_doctype=None, max_bytes=MAX_XML_BYTES,
                      max_depth=MAX_DEPTH, max_nodes=MAX_NODES):
    """Return an ElementTree root in one bounded parse with the shared policy.

    A caller may lower the byte, depth and node limits (never raise the
    provider ceilings), or name an expected document type for an inert external
    DTD declaration. Its resource is never loaded; internal subsets and entities
    remain forbidden. The default rejects all DTD declarations.
    """
    from xml.etree import ElementTree as ET

    if external_doctype is not None and (type(external_doctype) is not str or not external_doctype):
        raise ValueError("external_doctype must be a nonempty name")
    root = _validate_xml(raw, external_doctype=external_doctype, target=ET.TreeBuilder(),
                         max_bytes=max_bytes, max_depth=max_depth, max_nodes=max_nodes)
    if external_doctype is not None and root.tag != external_doctype:
        raise ValueError("unexpected XML root for external DTD profile")
    return root


# Root signatures, not schema or semantic validation. A root can have several
# candidates (notably a namespace-free article). Unknown XML remains usable.
_XML_PROFILE_ROOTS = {
    "graphml": ("{http://graphml.graphdrawing.org/xmlns}graphml",),
    "gexf": ("{http://gexf.net/1.3}gexf", "{http://www.gexf.net/1.2draft}gexf"),
    "sbml": ("{http://www.sbml.org/sbml/level3/version2/core}sbml",
             "{http://www.sbml.org/sbml/level3/version1/core}sbml"),
    "cellml": tuple("{http://www.cellml.org/cellml/" + version + "#}model"
                    for version in ("1.0", "1.1", "2.0")),
    "jats": ("article",),
    "ssml": ("{http://www.w3.org/2001/10/synthesis}speak",),
    "kml": ("{http://www.opengis.net/kml/2.2}kml",),
    "gpx": ("{http://www.topografix.com/GPX/1/1}gpx", "{http://www.topografix.com/GPX/1/0}gpx"),
    "odf": tuple("{urn:oasis:names:tc:opendocument:xmlns:office:1.0}" + name
                 for name in ("document", "document-content", "document-styles",
                              "document-meta", "document-settings")) +
           ("{urn:oasis:names:tc:opendocument:xmlns:manifest:1.0}manifest",),
    "xhtml": ("{http://www.w3.org/1999/xhtml}html",),
    "epub": ("{urn:oasis:names:tc:opendocument:xmlns:container}container",
             "{http://www.idpf.org/2007/opf}package",
             "{http://www.daisy.org/z3986/2005/ncx/}ncx"),
    "rss": ("rss",),
    "atom": ("{http://www.w3.org/2005/Atom}feed", "{http://www.w3.org/2005/Atom}entry"),
    "xbrl": ("{http://www.xbrl.org/2003/instance}xbrl",),
    "tei": ("{http://www.tei-c.org/ns/1.0}TEI", "{http://www.tei-c.org/ns/1.0}teiCorpus"),
    "docbook": ("{http://docbook.org/ns/docbook}book", "{http://docbook.org/ns/docbook}article",
                "book", "article"),
    "svg": ("{http://www.w3.org/2000/svg}svg", "svg"),
    "mathml": ("{http://www.w3.org/1998/Math/MathML}math", "math"),
    "rdfxml": ("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}RDF",),
    "musicxml": ("score-partwise", "score-timewise"),
    "phyloxml": ("{http://www.phyloxml.org}phyloxml",),
    "pubmed": ("PubmedArticleSet",),
    "junit": ("testsuite", "testsuites"),
}


def xml_profile(raw, *, external_doctype=None):
    """Return root-based format candidates after the existing XML preflight.

    Candidates are not validation against a schema, version, or domain model.
    No external schemas, links, imports, or DTD resources are loaded.
    """
    root = parse_xml_element(raw, external_doctype=external_doctype)
    return {"root": root.tag,
            "candidates": [name for name, roots in _XML_PROFILE_ROOTS.items()
                           if root.tag in roots]}


def parse_xml_document(raw):
    """Return a bounded native DOM; caller owns the document (use with/unlink)."""
    _validate_xml(raw)
    try:
        document = minidom.parseString(raw)
    except expat.ExpatError as exc:
        raise ValueError("invalid XML document") from exc
    if sum(1 for _ in _walk(document)) > MAX_NODES:
        document.unlink()
        raise ValueError("XML node limit exceeded")
    return document


def _walk(node):
    """Preorder traversal; no sorting, dropping or namespace normalization."""
    yield node
    for child in node.childNodes:
        yield from _walk(child)


def _native_fields(node):
    """Common low-level serialization input, with native DOM children."""
    if node.nodeType == Node.ELEMENT_NODE:
        return ("element", node.tagName,
                {key: "" if key == "xmlns" and value is None else value
                 for key, value in node.attributes.items()}, node.childNodes, None)
    if node.nodeType == Node.PROCESSING_INSTRUCTION_NODE:
        return ("pi", node.target, None, (), node.data)
    kinds = {Node.TEXT_NODE: "text", Node.CDATA_SECTION_NODE: "cdata",
             Node.COMMENT_NODE: "comment"}
    if node.nodeType not in kinds:
        raise ValueError("unsupported XML node")
    return (kinds[node.nodeType], None, None, (), node.data)


def xml_to_structure(raw):
    """Project the native document to JSON without losing prefixes or mixed content."""
    def convert(node):
        kind, name, attributes, children, text = _native_fields(node)
        if kind == "element":
            return {"kind": kind, "name": name, "attributes": attributes,
                    "children": [convert(child) for child in children]}
        if kind == "pi":
            return {"kind": kind, "target": name, "text": text}
        return {"kind": kind, "text": text}

    with parse_xml_document(raw) as document:
        return {"schema": SCHEMA, "children": [convert(node) for node in document.childNodes]}


# Apple's normal FCPXML header declares only the root name. Never pass this marker
# to a DTD parser: remove that exact declaration from the XML prolog in opt-in mode.
_FCPXML_HEADER = b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n'
_FCPXML_MARKER = re.compile(rb'\A(?P<before>(?:\xef\xbb\xbf)?(?:<\?xml[ \t\r\n][^?<>]{0,128}\?>)?[ \t\r\n]*)<!DOCTYPE fcpxml>')


def _require_fcpxml_root(tree):
    root = next(child for child in tree["children"] if child["kind"] == "element")
    if root["name"] != "fcpxml" or root["attributes"].get("xmlns"):
        raise ValueError("expected an unnamespaced fcpxml root")
    return tree


def fcpxml_to_structure(raw):
    """Use the regular bounded XML reader without resolving a DTD."""
    if len(raw) > MAX_XML_BYTES:
        raise ValueError("XML input size limit exceeded")
    xml = _FCPXML_MARKER.sub(rb'\g<before>', raw, count=1)
    return _require_fcpxml_root(xml_to_structure(xml))


def structure_to_fcpxml(tree):
    """Write FCPXML's header around an exactly round-trippable ordered tree."""
    payload = structure_to_xml(tree)
    _require_fcpxml_root(tree)
    result = _FCPXML_HEADER + payload
    if len(result) > MAX_XML_BYTES:
        raise ValueError("XML output size limit exceeded")
    return result


def _structured_fields(node):
    if type(node) is not dict:
        raise ValueError("invalid XML node")
    kind = node.get("kind")
    if kind == "element":
        if (set(node) != {"kind", "name", "attributes", "children"}
                or type(node["attributes"]) is not dict or type(node["children"]) is not list):
            raise ValueError("invalid element")
        return kind, node["name"], node["attributes"], node["children"], None
    if kind == "pi":
        if set(node) != {"kind", "target", "text"}:
            raise ValueError("invalid processing instruction")
        return kind, node["target"], None, (), node["text"]
    if set(node) != {"kind", "text"}:
        raise ValueError("invalid XML content")
    return kind, None, None, (), node["text"]


def _render_nodes(children, fields):
    """One bounded serializer for both native nodes and the JSON projection."""
    parts = []
    size = nodes = 0

    def emit(text):
        nonlocal size
        raw = text.encode("utf-8")
        size += len(raw)
        if size > MAX_XML_BYTES:
            raise ValueError("XML size limit exceeded")
        parts.append(raw)

    def string(value):
        if type(value) is not str or len(value) > MAX_XML_BYTES:
            raise ValueError("XML node fields must be bounded strings")
        return value

    def visit(node, depth):
        nonlocal nodes
        nodes += 1
        if depth > MAX_DEPTH + 1 or nodes > MAX_NODES:
            raise ValueError("XML tree limit exceeded")
        kind, name, attrs, descendants, text = fields(node)
        if kind == "element":
            name = string(name)
            emit("<" + name)
            for key, value in attrs.items():
                emit(" " + string(key) + "=" + quoteattr(string(value)))
            emit(">")
            for child in descendants:
                visit(child, depth + 1)
            emit("</" + name + ">")
            return
        value = string(text)
        if kind == "pi":
            emit("<?" + string(name) + " " + value + "?>")
        elif kind == "text":
            emit(escape(value, {"\r": "&#13;"}))
        elif kind == "cdata":
            emit("<![CDATA[" + value + "]]>")
        elif kind == "comment":
            emit("<!--" + value + "-->")
        else:
            raise ValueError("unsupported XML node")

    for node in children:
        visit(node, 1)
    return b"".join(parts)


def structure_to_xml(tree):
    """Serialize an explicit tree, reparse, and reject structural loss or injection."""
    if (type(tree) is not dict or set(tree) != {"schema", "children"}
            or tree["schema"] != SCHEMA or type(tree["children"]) is not list):
        raise ValueError("invalid XML structure")
    result = _render_nodes(tree["children"], _structured_fields)
    if xml_to_structure(result) != tree:
        raise ValueError("XML structure does not round-trip")
    return result



# 🌳 Nested notation: one element per line, children indented below it, like YAML.
#
#   math display=block        ← name, then attributes (bare or "JSON-quoted")
#     mfrac                   ← a trailing ":" is optional for a parent
#       mrow [mi: a, mo: +, mi: b]   ← [ ] lists children on one line
#       mi: c                 ← "name: text" is an element holding text
#     | some text             ← "| text" is a text child (mixed content)
#   # a whole-line comment
#
# Any XML vocabulary (MathML, SVG, XHTML, ...) is written the same way; the
# result goes through structure_to_xml, so the usual reparse and limits apply.
_NESTED_NAME = re.compile(r"[^\W\d][\w.\-]*(?::[^\W\d][\w.\-]*)?")
_NESTED_BARE = re.compile(r'[^\s\[\],"]+')


def nested_to_structure(text):
    """Read the nested notation into the ordered JSON tree (``ironmate-xml-structure/1``)."""
    if type(text) is not str or len(text.encode("utf-8")) > MAX_XML_BYTES:
        raise ValueError("nested markup requires bounded text")
    decoder = json.JSONDecoder()

    def fail(number, message):
        raise ValueError(f"line {number}: {message}")

    def quoted(line, at, number):
        try:
            value, end = decoder.raw_decode(line, at)
        except json.JSONDecodeError:
            fail(number, "unterminated quoted text")
        if type(value) is not str:
            fail(number, "quoted text must be a string")
        return value, end

    def skip(line, at):
        while at < len(line) and line[at] == " ":
            at += 1
        return at

    def add_text(children, value):
        if not value:
            return
        if children and children[-1]["kind"] == "text":
            children[-1]["text"] += value
        else:
            children.append({"kind": "text", "text": value})

    def element(line, at, number, depth, flow):
        if depth > MAX_DEPTH:
            fail(number, "nesting too deep")
        match = _NESTED_NAME.match(line, at)
        if not match:
            fail(number, "expected an element name, '| text' or quoted text")
        node = {"kind": "element", "name": match.group(), "attributes": {}, "children": []}
        at = skip(line, match.end())
        while at < len(line) and line[at] not in ":[],":
            key = _NESTED_NAME.match(line, at)
            if not key or line[key.end():key.end() + 1] != "=":
                fail(number, "expected name=value")
            at = key.end() + 1
            if line[at:at + 1] == '"':
                value, at = quoted(line, at, number)
            else:
                bare = _NESTED_BARE.match(line, at)
                if not bare:
                    fail(number, f"missing value for {key.group()}")
                value, at = bare.group(), bare.end()
                if value.endswith(":") and (at == len(line) or line[at] == " "):
                    value, at = value[:-1], at - 1  # "x=1: text" separates text
            if key.group() in node["attributes"]:
                fail(number, f"duplicate attribute {key.group()}")
            node["attributes"][key.group()] = value
            at = skip(line, at)
        if line[at:at + 1] == "[":
            at = items(line, at + 1, number, depth + 1, node["children"])
        elif line[at:at + 1] == ":":
            at = skip(line, at + 1)
            if line[at:at + 1] == '"':
                value, at = quoted(line, at, number)
            elif flow:
                end = at
                while end < len(line) and line[end] not in ",]":
                    end += 1
                value, at = line[at:end].strip(), end
            else:
                value, at = line[at:].strip(), len(line)
            add_text(node["children"], value)
        return node, skip(line, at)

    def items(line, at, number, depth, children):
        at = skip(line, at)
        if line[at:at + 1] == "]":
            return at + 1
        while True:
            if line[at:at + 1] == '"':
                value, at = quoted(line, at, number)
                add_text(children, value)
                at = skip(line, at)
            else:
                node, at = element(line, at, number, depth, True)
                children.append(node)
            if line[at:at + 1] == "]":
                return at + 1
            if line[at:at + 1] != ",":
                fail(number, "expected ',' or ']'")
            at = skip(line, at + 1)

    top = []
    stack = [[-1, top, None]]  # indent, children, indent of those children
    for number, raw in enumerate(text.splitlines(), 1):
        content = raw.lstrip(" ")
        if not content.strip() or content.startswith("#"):
            continue
        if content[0] == "\t":
            fail(number, "indent with spaces, not tabs")
        indent = len(raw) - len(content)
        while stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1]
        if parent[2] is None:
            parent[2] = indent
        elif parent[2] != indent:
            fail(number, "indentation does not match the lines above")
        if len(stack) > MAX_DEPTH:
            fail(number, "nesting too deep")
        content = content.rstrip()
        if content[0] in '|"':
            value = content[1:].strip() if content[0] == "|" else content
            if value.startswith('"'):
                rest = value
                value, end = quoted(rest, 0, number)
                if rest[end:].strip():
                    fail(number, "text after quoted text")
            add_text(parent[1], value)
            continue
        node, end = element(content, 0, number, len(stack), False)
        if end != len(content):
            fail(number, f"unexpected {content[end]!r}")
        parent[1].append(node)
        stack.append([indent, node["children"], None])
    return {"schema": SCHEMA, "children": top}


def nested_to_xml(text):
    """Nested notation → XML bytes, reparsed and checked like any structure."""
    return structure_to_xml(nested_to_structure(text))


def xml_to_nested(raw):
    """XML → nested notation, one element per line (the reverse of nested_to_xml).

    Whitespace-only text between elements and comments are dropped; CDATA
    becomes text; a processing instruction is refused.
    """
    def scalar(value, flow=False):
        if (value == value.strip() and "\n" not in value and "\r" not in value
                and not value.startswith(('"', "|", "#")) and not (flow and ("," in value or "]" in value))):
            return value
        return json.dumps(value, ensure_ascii=False)

    def attribute(value):
        bare = _NESTED_BARE.fullmatch(value)
        return value if bare and not value.endswith(":") else json.dumps(value, ensure_ascii=False)

    def content(children):
        result = []
        for node in children:
            if node["kind"] == "pi":
                raise ValueError("processing instructions have no nested form")
            if node["kind"] == "comment" or (node["kind"] in ("text", "cdata") and not node["text"].strip()):
                continue
            result.append(node if node["kind"] == "element" else {"kind": "text", "text": node["text"]})
        return result

    lines = []

    def emit(node, depth):
        pad = "  " * depth
        if node["kind"] == "text":
            lines.append(f"{pad}| {scalar(node['text'])}")
            return
        head = pad + node["name"] + "".join(
            f" {key}={attribute(value)}" for key, value in node["attributes"].items())
        children = content(node["children"])
        if len(children) == 1 and children[0]["kind"] == "text":
            lines.append(f"{head}: {scalar(children[0]['text'])}")
            return
        leaves = [child for child in children if child["kind"] == "element" and not child["attributes"]
                  and [grand["kind"] for grand in content(child["children"])] in ([], ["text"])]
        if children and len(leaves) == len(children):  # short leaves fit on one line: mrow [mi: a, mo: +]
            flow = head + " [" + ", ".join(
                leaf["name"] + "".join(f": {scalar(grand['text'], True)}" for grand in content(leaf["children"]))
                for leaf in leaves) + "]"
            if len(flow) <= 100:
                lines.append(flow)
                return
        lines.append(head)
        for child in children:
            emit(child, depth + 1)

    for node in content(xml_to_structure(raw)["children"]):
        emit(node, 0)
    return "\n".join(lines) + "\n"


def _native_signature(children):
    """Compare ordered DOM content and actual namespaces (not JSON or byte spelling)."""
    result = []
    for node in children:
        kind, name, attrs, descendants, value = _native_fields(node)
        if kind == "element":
            attribute_names = tuple(sorted(
                (a.name, a.namespaceURI or "", a.value or "")
                for a in node.attributes.values()))
            result.append((kind, name, node.namespaceURI or "", attribute_names,
                           _native_signature(descendants)))
        elif kind == "text":
            if not value:
                continue
            if result and result[-1][0] == "text":
                result[-1] = ("text", result[-1][1] + value)
            else:
                result.append(("text", value))
        else:
            result.append((kind, name, value))
    return tuple(result)


def serialize_xml_document(document):
    """Write a native DOM without projecting it to JSON; verify qualified names."""
    if document.nodeType != Node.DOCUMENT_NODE:
        raise ValueError("expected an XML document")
    result = _render_nodes(document.childNodes, _native_fields)
    with parse_xml_document(result) as restored:
        if _native_signature(document.childNodes) != _native_signature(restored.childNodes):
            raise ValueError("native XML structure or namespace changed during serialization")
    return result


def _expanded_name(name):
    if type(name) is not str or not name or len(name) > 1024:
        raise ValueError("expected a bounded expanded name")
    if name.startswith("{"):
        namespace, separator, local = name[1:].partition("}")
        if not separator or not namespace or not local or ":" in local or "{" in local or "}" in local:
            raise ValueError("expected {namespace-uri}local-name")
        return namespace, local
    if ":" in name or "{" in name or "}" in name:
        raise ValueError("use expanded names, not namespace prefixes, in selectors")
    return None, name


def element_children(node):
    """Return only direct DOM element children, in document order."""
    return [child for child in node.childNodes if child.nodeType == Node.ELEMENT_NODE]


def child_element(node, namespace, name, *, required=True):
    """Resolve a direct expanded-name child; reject ambiguous matches."""
    matches = [] if node is None else [
        child for child in element_children(node)
        if (child.namespaceURI, child.localName) == (namespace, name)
    ]
    if required and len(matches) != 1:
        raise ValueError(f"expected exactly one native {name} element")
    if len(matches) > 1:
        raise ValueError("ambiguous native " + name)
    return matches[0] if matches else None


def select_element(document, path):
    """Select a unique element by root-to-child expanded names, optional attributes/index.

    Each step is a name or {name, attributes?, index?}. Index is zero-based
    among matching siblings; without it, exactly one match is required.
    """
    if not isinstance(path, list) or not 1 <= len(path) <= MAX_DEPTH:
        raise ValueError("expected a nonempty root-to-element path")
    candidates = [document.documentElement]
    for step in path:
        if isinstance(step, str):
            step = {"name": step}
        if (type(step) is not dict or "name" not in step
                or not set(step) <= {"name", "attributes", "index"}):
            raise ValueError("invalid XML selector")
        namespace, local = _expanded_name(step["name"])
        attrs = step.get("attributes", {})
        if type(attrs) is not dict or any(type(value) is not str for value in attrs.values()):
            raise ValueError("selector attributes must be exact strings")
        filters = [(*_expanded_name(key), value) for key, value in attrs.items()]
        matches = [node for node in candidates
                   if (node.namespaceURI, node.localName) == (namespace, local)
                   and all(node.hasAttributeNS(ns, name)
                           and node.getAttributeNS(ns, name) == value
                           for ns, name, value in filters)]
        if "index" in step:
            index = step["index"]
            if type(index) is not int or not 0 <= index < len(matches):
                raise ValueError("XML selector index out of range")
            selected = matches[index]
        elif len(matches) == 1:
            selected = matches[0]
        else:
            raise ValueError("XML selector must match exactly one element")
        candidates = element_children(selected)
    return selected


def _attribute_namespace(element, name):
    """Resolve an attribute QName using existing in-scope bindings."""
    if type(name) is not str or not name or len(name) > 1024 or name.count(":") > 1:
        raise ValueError("invalid attribute name")
    if name == "xmlns" or name.startswith("xmlns:"):
        raise ValueError("namespace declaration edits are not supported")
    if ":" not in name:
        return None, name
    prefix, local = name.split(":")
    if not prefix or not local:
        raise ValueError("invalid attribute QName")
    if prefix == "xml":
        return "http://www.w3.org/XML/1998/namespace", local
    current = element
    while current.nodeType == Node.ELEMENT_NODE:
        bound = current.getAttribute("xmlns:" + prefix)
        if bound:
            return bound, local
        current = current.parentNode
    raise ValueError("attribute prefix is not bound")


def _fragment(document, text):
    if type(text) is not str:
        raise ValueError("fragment must be an XML string")
    with parse_xml_document(text.encode("utf-8")) as parsed:
        if len(parsed.childNodes) != 1:
            raise ValueError("expected one standalone XML element")
        return document.importNode(parsed.documentElement, True)


def _namespace_scope(node):
    """In-scope bindings, including the implicit empty default namespace."""
    scope = {"xmlns": ""}
    ancestors = []
    while node is not None and node.nodeType == Node.ELEMENT_NODE:
        ancestors.append(node)
        node = node.parentNode
    for element in reversed(ancestors):
        for attribute in element.attributes.values():
            if attribute.name == "xmlns" or attribute.prefix == "xmlns":
                scope[attribute.name] = attribute.value or ""
    return scope


def _inherited_xml_context(node):
    """Conservative check of inherited XML context; do not rewrite xml:base."""
    language = space = None
    bases = []
    while node is not None and node.nodeType == Node.ELEMENT_NODE:
        if language is None and node.hasAttribute("xml:lang"):
            language = node.getAttribute("xml:lang")
        if space is None and node.hasAttribute("xml:space"):
            space = node.getAttribute("xml:space")
        if node.hasAttribute("xml:base"):
            bases.append(node.getAttribute("xml:base"))
        node = node.parentNode
    return language, space, tuple(reversed(bases))


def _insert_at(parent, element, index):
    children = element_children(parent)
    if type(index) is not int or not 0 <= index <= len(children):
        raise ValueError("insertion index out of range")
    parent.insertBefore(element, children[index] if index < len(children) else None)


def _require_element_content(parent):
    if any(c.nodeType == Node.CDATA_SECTION_NODE or
           (c.nodeType == Node.TEXT_NODE and c.data.strip()) for c in parent.childNodes):
        raise ValueError("cannot transfer elements through mixed-content parents")


def _transfer_subtree(document, source, destination, index, *, move=False):
    """Copy/move native nodes, retaining source bindings at the new root."""
    if move and source is source.ownerDocument.documentElement:
        raise ValueError("cannot move the document root")
    ancestor = destination
    while ancestor is not None:
        if ancestor is source:
            raise ValueError("cannot transfer an element into its own subtree")
        ancestor = ancestor.parentNode
    _require_element_content(destination)
    if move:
        _require_element_content(source.parentNode)
    if _inherited_xml_context(source.parentNode) != _inherited_xml_context(destination):
        raise ValueError("inherited xml:lang/space/base context differs")
    scope = _namespace_scope(source)
    destination_scope = _namespace_scope(destination)
    element = source if move else document.importNode(source, True)
    # Do not guess which strings are QName-valued. Preserve all source bindings,
    # including an empty default namespace, when changing scope.
    for name, uri in scope.items():
        if not element.hasAttribute(name) and destination_scope.get(name, "") != uri:
            element.setAttributeNS("http://www.w3.org/2000/xmlns/", name, uri)
    if move:
        source.parentNode.removeChild(source)
    _insert_at(destination, element, index)


def _apply_xml_rule(document, rule, imported):
    required = {
        "set-attribute": {"name", "value"}, "remove-attribute": {"name"},
        "set-text": {"value"}, "insert": {"index", "xml"},
        "remove": set(), "replace": {"xml"}, "reorder": {"order"},
        "move": {"destination", "index"}, "copy": {"destination", "index"},
        "import": {"source", "source_path", "index"},
    }
    if type(rule) is not dict or type(rule.get("operation")) is not str:
        raise ValueError("invalid XML edit rule")
    operation = rule["operation"]
    fields = required.get(operation)
    if fields is None:
        raise ValueError("invalid XML edit operation")
    fields = fields | {"operation", "path"}
    optional = {"expected"} if operation in ("set-attribute", "remove-attribute", "set-text") else set()
    if not fields <= set(rule) <= fields | optional:
        raise ValueError("invalid XML edit rule fields")
    if "expected" in rule and type(rule["expected"]) is not str:
        raise ValueError("expected old value must be a string")
    node = select_element(document, rule["path"])
    if operation in ("set-attribute", "remove-attribute"):
        name = rule["name"]
        namespace, local = _attribute_namespace(node, name)
        existing = node.getAttributeNodeNS(namespace, local)
        if "expected" in rule and (existing is None or existing.value != rule["expected"]):
            raise ValueError("expected old attribute value does not match")
        if operation == "remove-attribute":
            if existing is None:
                raise ValueError("attribute not found")
            node.removeAttributeNode(existing)
        else:
            value = rule["value"]
            if type(value) is not str:
                raise ValueError("attribute value must be a string")
            if existing is None:
                node.setAttributeNS(namespace, name, value)
            else:
                existing.value = value
    elif operation == "set-text":
        value = rule["value"]
        children = list(node.childNodes)
        if (type(value) is not str or len(children) > 1
                or any(c.nodeType not in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE) for c in children)):
            raise ValueError("set-text requires a leaf containing only one text/CDATA node or none")
        if "expected" in rule and (children[0].data if children else "") != rule["expected"]:
            raise ValueError("expected old text does not match")
        if children and not value:
            node.removeChild(children[0])
        elif children:
            children[0].data = value
        elif value:
            node.appendChild(document.createTextNode(value))
    elif operation == "insert":
        _insert_at(node, _fragment(document, rule["xml"]), rule["index"])
    elif operation in ("move", "copy"):
        destination = select_element(document, rule["destination"])
        _transfer_subtree(document, node, destination, rule["index"],
                          move=operation == "move")
    elif operation == "import":
        name = rule["source"]
        if type(name) is not str or name not in imported:
            raise ValueError("unknown XML import source")
        source = select_element(imported[name], rule["source_path"])
        _transfer_subtree(document, source, node, rule["index"])
    elif operation in ("remove", "replace"):
        if node is document.documentElement:
            raise ValueError("cannot remove or replace the document root")
        if operation == "remove":
            node.parentNode.removeChild(node)
        else:
            node.parentNode.replaceChild(_fragment(document, rule["xml"]), node)
    else:
        children = list(node.childNodes)
        elements = element_children(node)
        order = rule["order"]
        if (type(order) is not list or any(type(i) is not int for i in order)
                or sorted(order) != list(range(len(elements)))):
            raise ValueError("reorder requires a permutation of element indexes")
        if any(c.nodeType == Node.CDATA_SECTION_NODE or
               (c.nodeType == Node.TEXT_NODE and c.data.strip()) for c in children):
            raise ValueError("cannot reorder mixed-content elements")
        reordered = iter(elements[i] for i in order)
        for child in children:
            node.removeChild(child)
        for child in children:
            node.appendChild(next(reordered) if child.nodeType == Node.ELEMENT_NODE else child)


def edit_xml(raw, rules, *, sources=None):
    """Apply a bounded sequential native edit batch; import named XML bytes.

    Source documents are immutable. All rules must succeed before bytes are
    returned. No-op edits return the original bytes.
    """
    if type(rules) is not list or not 1 <= len(rules) <= 64:
        raise ValueError("expected 1–64 XML edit rules")
    if sources is None:
        sources = {}
    if (type(sources) is not dict or len(sources) > MAX_IMPORT_SOURCES
            or any(type(name) is not str or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name)
                   or type(data) is not bytes or len(data) > MAX_XML_BYTES
                   for name, data in sources.items())):
        raise ValueError("expected at most eight named bounded XML source documents")
    with ExitStack() as stack:
        document = stack.enter_context(parse_xml_document(raw))
        imported = {name: stack.enter_context(parse_xml_document(data))
                    for name, data in sources.items()}
        before = _native_signature(document.childNodes)
        for rule in rules:
            _apply_xml_rule(document, rule, imported)
            # Bound every intermediate document and reject accidental namespace
            # rebinding/injection, not just the final result.
            result = serialize_xml_document(document)
        if _native_signature(document.childNodes) == before:
            return raw
        return result


def diff_xml(before, after, *, max_changes=256):
    """Bounded structural edit report, not an executable patch or identity guess.

    Compare ordered native signatures. Paths are zero-based positions of
    all children (adjacent text coalesced), not edit selectors. Values are
    summarized by hashes; exact reorder is recognized without inventing
    identities. An unmatched range is reported as a range, not a guessed move.
    """
    if type(max_changes) is not int or not 1 <= max_changes <= 1024:
        raise ValueError("max_changes must be between 1 and 1024")
    with parse_xml_document(before) as first, parse_xml_document(after) as second:
        old, new = (_native_signature(doc.childNodes) for doc in (first, second))
    changes = []
    truncated = False

    def digest(value):
        return hashlib.sha256(json.dumps(value, ensure_ascii=False,
                            separators=(",", ":")).encode("utf-8")).hexdigest()

    def record(kind, old_path, new_path, left, right, **detail):
        nonlocal truncated
        if len(changes) == max_changes:
            truncated = True
            return
        changes.append({"kind": kind, "before_path": list(old_path),
                        "after_path": list(new_path), "before_sha256": digest(left),
                        "after_sha256": digest(right), **detail})

    def shape(node):
        if node[0] == "element":
            return node[:3]
        if node[0] == "pi":
            return node[:2]
        return node[:1]

    def compare_node(left, right, old_path, new_path):
        if left == right or truncated:
            return
        if shape(left) != shape(right):
            record("node-changed", old_path, new_path, left, right)
        elif left[0] == "element":
            if left[3] != right[3]:
                old_attrs = {(name, ns): value for name, ns, value in left[3]}
                new_attrs = {(name, ns): value for name, ns, value in right[3]}
                names = [{"name": name, "namespace": ns}
                         for name, ns in sorted(old_attrs.keys() | new_attrs.keys())
                         if old_attrs.get((name, ns)) != new_attrs.get((name, ns))]
                record("attributes-changed", old_path, new_path, left[3], right[3],
                       attributes=names, element=left[1])
            compare_children(left[4], right[4], old_path, new_path)
        else:
            record(left[0] + "-changed", old_path, new_path, left, right)

    def compare_children(left, right, old_path, new_path):
        if left == right or truncated:
            return
        if len(left) == len(right) and Counter(left) == Counter(right):
            # Duplicates are not stable identities. Only report a permutation
            # when every exact child signature is unique.
            detail = {"count": len(left)}
            if len(set(left)) == len(left):
                positions = {node: index for index, node in enumerate(left)}
                detail["order"] = [positions[node] for node in right]
            record("children-reordered", old_path, new_path, left, right, **detail)
            return
        start = 0
        while start < min(len(left), len(right)) and left[start] == right[start]:
            start += 1
        old_end, new_end = len(left), len(right)
        while old_end > start and new_end > start and left[old_end - 1] == right[new_end - 1]:
            old_end -= 1
            new_end -= 1
        a, b = left[start:old_end], right[start:new_end]
        if len(a) == len(b) and all(shape(x) == shape(y) for x, y in zip(a, b)):
            for index, (x, y) in enumerate(zip(a, b), start):
                if truncated:
                    break
                compare_node(x, y, (*old_path, index), (*new_path, index))
        else:
            record("children-changed", old_path, new_path, a, b,
                   before_range=[start, old_end], after_range=[start, new_end])

    compare_children(old, new, (), ())
    return {"schema": "ironmate-xml-diff/1", "bytes_equal": before == after,
            "structure_equal": old == new, "before_sha256": hashlib.sha256(before).hexdigest(),
            "after_sha256": hashlib.sha256(after).hexdigest(),
            "changes": changes, "truncated": truncated}


def read_ooxml_part(source, member):
    """Read exact OOXML XML/relationship bytes, retaining caller ZIP ownership."""
    return read_xml_package_part(source, member, package_format="ooxml")


_PACKAGE_MARKERS = {
    "ooxml": ("[Content_Types].xml", "_rels/.rels"),
    "odf": ("mimetype", "META-INF/manifest.xml"),
    "epub": ("mimetype", "META-INF/container.xml"),
}
_PACKAGE_SUFFIXES = {
    "ooxml": (".xml", ".rels"),
    "odf": (".xml",),
    "epub": (".xml", ".opf", ".ncx", ".xhtml", ".svg"),
}
_ODF_MIMETYPES = frozenset(
    ("application/vnd.oasis.opendocument." + family + suffix).encode("ascii")
    for family in ("text", "spreadsheet", "presentation", "graphics", "chart",
                   "formula", "image", "database", "text-master", "text-web")
    for suffix in ("", "-template")
)


def read_xml_package_part(source, member, *, package_format):
    """Read one named XML part of an OOXML, ODF or EPUB ZIP, without extraction.

    Marker checks identify a package family; this is not package conformance.
    ODF/EPUB package publication is deliberately not provided by this reader.
    """
    if type(package_format) is not str or package_format not in _PACKAGE_MARKERS:
        raise ValueError("unknown XML package format")
    if isinstance(source, ZipFile):
        return _read_xml_member(source, member, package_format)
    with ZipFile(source) as package:
        return _read_xml_member(package, member, package_format)


def _read_bounded_member(package, member, limit, label):
    info = package.getinfo(member)
    if (info.is_dir() or info.flag_bits & 1 or stat.S_ISLNK(info.external_attr >> 16)
            or info.file_size > limit):
        raise ValueError(f"unsupported {label} part")
    with package.open(info) as stream:
        raw = stream.read(limit + 1)
    if len(raw) != info.file_size:
        raise ValueError(f"{label} part size mismatch")
    return raw


def _read_xml_member(package, member, package_format):
    label = package_format.upper()
    if (type(member) is not str or "\\" in member
            or not member.endswith(_PACKAGE_SUFFIXES[package_format])
            or any(p in ("", ".", "..") for p in member.split("/"))):
        raise ValueError(f"expected an exact {label} XML part name")
    infos = package.infolist()
    if len(infos) > 10000:
        raise ValueError(f"{label} member limit exceeded")
    names = {info.filename for info in infos}
    if (len(names) != len(infos)
            or not (set(_PACKAGE_MARKERS[package_format]) | {member}) <= names):
        raise ValueError(f"missing or duplicate {label} package parts")
    if package_format != "ooxml":
        mime = _read_bounded_member(package, "mimetype", 256, label)
        if (package_format == "odf" and mime not in _ODF_MIMETYPES
                or package_format == "epub" and mime != b"application/epub+zip"):
            raise ValueError(f"unexpected {label} mimetype")
    return _read_bounded_member(package, member, MAX_XML_BYTES, label)


def _relationship_source_dir(part):
    """Return the owning part directory for an OPC relationship member."""
    import posixpath

    if (type(part) is not str or not part or "\\" in part
            or any(p in ("", ".", "..") for p in part.split("/"))):
        raise ValueError("invalid_rels_path")
    if part == "_rels/.rels":
        return ""
    # Root-level source parts use _rels/name.xml.rels; nested parts
    # use directory/_rels/name.xml.rels.
    parent, _, rel_file = part.rpartition("/")
    if not (parent == "_rels" or parent.endswith("/_rels")):
        raise ValueError("invalid_rels_path")
    if not rel_file.endswith(".rels") or rel_file == ".rels":
        raise ValueError("invalid_rels_path")
    return posixpath.dirname(parent)


def openxml_relationship_target(part, target):
    """Resolve an internal OPC relationship URI to a ZIP member, without I/O.

    The part is the relationship member, not the owning document. Relative
    and package-absolute paths are supported; escaping the package, external
    URLs, invalid percent encoding, backslashes and query strings are rejected.
    A fragment is not part of the target member name.
    """
    import posixpath
    from urllib.parse import unquote, urlsplit

    directory = _relationship_source_dir(part)
    if (type(target) is not str or not target or len(target) > 16384
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in target)
            or "\\" in target or re.search(r"%(?![0-9a-fA-F]{2})", target)):
        raise ValueError("invalid_target")
    try:
        url = urlsplit(target)
        path = unquote(url.path, errors="strict")
    except (ValueError, UnicodeError) as exc:
        raise ValueError("invalid_target") from exc
    if (url.scheme or url.netloc or url.query or not path or "\\" in path
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in path)):
        raise ValueError("invalid_target")
    # Keep package-absolute paths relative until after normalization so
    # '/../../x' cannot be silently clamped to '/x'.
    resolved = posixpath.normpath(
        path[1:] if path.startswith("/") else posixpath.join(directory, path))
    if (resolved in (".", "..") or resolved.startswith(("../", "/"))
            or path.endswith("/")):
        raise ValueError("invalid_target")
    return resolved


def _relationship_rows(root, part, *, include_targets=False):
    """Shared relationship decoder; issues have the existing probe vocabulary."""
    ns = "{http://schemas.openxmlformats.org/package/2006/relationships}"
    rows, issues = [], []
    if root.tag != ns + "Relationships":
        return rows, [{"kind": "invalid_relationships_root", "part": part}]
    try:
        _relationship_source_dir(part)
    except ValueError:
        return rows, [{"kind": "invalid_rels_path", "part": part}]
    seen = set()
    for rel in root:
        if rel.tag != ns + "Relationship":
            issues.append({"kind": "invalid_relationship", "part": part})
            continue
        identity = rel.get("Id")
        if not identity or identity in seen:
            issues.append({"kind": "duplicate_or_empty_id", "part": part})
        seen.add(identity)
        mode, target = rel.get("TargetMode", "Internal"), rel.get("Target", "")
        row = {"id": identity, "type": rel.get("Type"), "mode": mode, "member": None}
        if include_targets and mode != "External":
            row["target"] = target
        rows.append(row)
        if mode == "External":
            continue
        try:
            if mode != "Internal":
                raise ValueError("invalid_target")
            row["member"] = openxml_relationship_target(part, target)
        except ValueError:
            issues.append({"kind": "invalid_target", "part": part})
    return rows, issues


def openxml_relationships(raw, part, *, max_bytes=MAX_XML_BYTES):
    """Return ordered relationship identities/types/resolved members and findings.

    Use this read-only decoder in editing consumers; no target is fetched or
    extracted. External target text is omitted. Consumers choose allowed types,
    require findings to be empty, and check selected members against their ZIP.
    """
    _positive_xml_limit(max_bytes, "max_bytes")
    if type(raw) is not bytes or len(raw) > max_bytes:
        raise ValueError("XML requires bytes within the size limit")
    root = parse_xml_element(raw)
    rows, issues = _relationship_rows(root, part)
    return {"relationships": rows, "issues": issues}


def inspect_openxml(source, *, max_members=2000, max_xml_bytes=MAX_XML_BYTES,
                    max_total_bytes=64_000_000, include_relationships=False):
    """Read-only, bounded OOXML ZIP structure probe; not an Office conformance check.

    Return XML root names/element counts and missing internal relationship targets.
    No text/cell contents are returned. Accept a path or bytes, without extracting.
    Opt in to member names and decoded relationship rows (including internal
    target text and owning part) for graph consumers. External target text is
    never returned. The default inventory retains its existing shape.
    """
    from zipfile import BadZipFile

    for name, limit in (("max_members", max_members), ("max_xml_bytes", max_xml_bytes),
                        ("max_total_bytes", max_total_bytes)):
        _positive_xml_limit(limit, name)
    package = BytesIO(bytes(source)) if isinstance(source, (bytes, bytearray, memoryview)) else source
    issues, parts, relationships = [], [], 0
    relationship_parts = {}
    try:
        with ZipFile(package) as archive:
            entries = archive.infolist()
            if len(entries) > max_members or sum(e.file_size for e in entries) > max_total_bytes:
                raise ValueError("package size or member count exceeds limit")
            names, seen_names = set(), set()
            for entry in entries:
                path = entry.filename
                if (not path or path.startswith("/") or "\\" in path
                        or any(p in ("", ".", "..") for p in path.rstrip("/").split("/"))):
                    raise ValueError("unsafe package member name")
                if entry.flag_bits & 1 or stat.S_ISLNK(entry.external_attr >> 16):
                    raise ValueError("encrypted or symbolic-link package member unsupported")
                if path in seen_names:
                    raise ValueError("duplicate package member")
                seen_names.add(path)
                if not entry.is_dir():
                    names.add(path)
            if "[Content_Types].xml" not in names:
                raise ValueError("not an OpenXML package (missing content types)")
            kind = ("pptx" if "ppt/presentation.xml" in names else
                    "xlsx" if "xl/workbook.xml" in names else
                    "docx" if "word/document.xml" in names else "other-openxml")
            for entry in entries:
                name = entry.filename
                if entry.is_dir() or not (name.endswith(".xml") or name.endswith(".rels")):
                    continue
                if entry.file_size > max_xml_bytes:
                    raise ValueError("XML part size exceeds limit")
                payload = _read_bounded_member(archive, name, min(max_xml_bytes, MAX_XML_BYTES), "OOXML")
                try:
                    root = parse_xml_element(payload)
                except ValueError as error:
                    if not isinstance(error.__cause__, expat.ExpatError):
                        raise
                    issues.append({"kind": "invalid_xml", "part": name})
                    continue
                parts.append({"path": name, "root": root.tag,
                              "elements": sum(1 for _ in root.iter())})
                if name == "[Content_Types].xml" and root.tag != (
                        "{http://schemas.openxmlformats.org/package/2006/content-types}Types"):
                    issues.append({"kind": "invalid_content_types_root", "part": name})
                if not name.endswith(".rels"):
                    continue
                rows, findings = _relationship_rows(
                    root, name, include_targets=include_relationships)
                if include_relationships:
                    try:
                        directory = _relationship_source_dir(name)
                    except ValueError:
                        pass  # The shared decoder already reported the invalid path.
                    else:
                        owner = name.rsplit("/", 1)[-1][:-5]
                        source_part = (None if name == "_rels/.rels" else
                                       f"{directory}/{owner}" if directory else owner)
                        relationship_parts[name] = {"source": source_part, "relationships": rows}
                relationships += len(rows)
                issues.extend(findings)
                for row in rows:
                    resolved = row["member"]
                    if resolved is not None and resolved not in names:
                        issues.append({"kind": "missing_target", "part": name, "target": resolved})
            result = {"kind": kind, "members": len(names), "xml_parts": parts,
                      "relationships": relationships, "issues": issues}
            if include_relationships:
                result.update(member_names=sorted(names), relationship_parts=relationship_parts)
            return result
    except BadZipFile as error:
        raise ValueError("invalid ZIP package") from error


def ordered_relationship_members(package, relationship_part, relationship_type, identities):
    """Resolve Office-declared order through the canonical local OPC decoder."""
    raw = _read_xml_member(package, relationship_part, "ooxml")
    report = openxml_relationships(raw, relationship_part, max_bytes=MAX_XML_BYTES)
    if report["issues"]:
        raise ValueError("invalid OOXML relationships: " + report["issues"][0]["kind"])
    by_id = {row["id"]: row for row in report["relationships"]}
    names = set(package.namelist())
    ordered = []
    for identity in identities:
        row = by_id.get(identity)
        if (row is None or row["type"] != relationship_type
                or row["mode"] != "Internal" or row["member"] not in names):
            raise ValueError("unresolved or unsupported Office relationship")
        info = package.getinfo(row["member"])
        if info.is_dir() or stat.S_ISLNK(info.external_attr >> 16) or info.flag_bits & 1:
            raise ValueError("unsafe Office relationship member")
        ordered.append(row["member"])
    if len(ordered) != len(set(ordered)):
        raise ValueError("duplicate Office relationship target")
    return ordered


def write_replaced_members(original, destination, replacements):
    """Common OOXML package update: keep member order, metadata and untouched bytes.

    Domain-specific validation and atomic publication remain the caller's job.
    """
    names = original.namelist()
    if len(names) != len(set(names)):
        raise ValueError("duplicate ZIP members unsupported")
    if not set(replacements) <= set(names):
        raise ValueError("replacement member not found")
    if any(type(value) is not bytes for value in replacements.values()):
        raise ValueError("replacement payloads must be bytes")
    # All current path-based callers publish to new files, buffer callers own
    # their output buffers. Never truncate an existing input package.
    mode = "x" if isinstance(destination, (str, Path)) else "w"
    with ZipFile(destination, mode) as output:
        output.comment = original.comment
        for entry in original.infolist():
            payload = (replacements[entry.filename] if entry.filename in replacements
                       else original.read(entry))
            output.writestr(copy(entry), payload)


def new_package_destination(source, destination):
    """Check a new destination; source=None is a newly created package."""
    if destination is None:
        raise ValueError("destination must be a new file distinct from source")
    target = Path(destination)
    if os.path.lexists(target) or (source is not None and Path(source).resolve() == target.resolve()):
        raise ValueError("destination must be a new file distinct from source")
    return target


@contextmanager
def stage_new_package(destination):
    """Publish a completed new OOXML package exclusively."""
    destination = Path(destination)
    with tempfile.TemporaryDirectory(prefix=".ooxml-edit-", dir=destination.parent) as staging:
        staged = Path(staging) / ("complete" + destination.suffix)
        yield staged
        os.link(staged, destination)


def publish_replaced_members(original, destination, replacements, *, validate=None):
    """Stage a member update, optionally validate it, then publish exclusively."""
    with stage_new_package(destination) as staged:
        write_replaced_members(original, staged, replacements)
        if validate is not None:
            validate(staged)


def edit_ooxml_part(source, destination, member, rules, *, validate=None, sources=None):
    """Edit one XML part and atomically publish a new package.

    Control/relationship parts require specialized Office operations.
    A caller may supply independent package validation before publication.
    """
    if not isinstance(member, str) or member == "[Content_Types].xml" or member.endswith(".rels"):
        raise ValueError("package control and relationship parts require specialized edits")
    with ZipFile(source) as original:
        entries = original.infolist()
        if len(entries) > 2000 or sum(info.file_size for info in entries) > 64_000_000:
            raise ValueError("package edit size or member limit exceeded")
        for info in entries:
            if (info.flag_bits & 1 or stat.S_ISLNK(info.external_attr >> 16)
                    or "\\" in info.filename
                    or any(p in ("", ".", "..") for p in info.filename.rstrip("/").split("/"))):
                raise ValueError("unsafe OOXML package member")
        raw = _read_xml_member(original, member, "ooxml")
        result = edit_xml(raw, rules, sources=sources)
        publish_replaced_members(original, destination, {member: result}, validate=validate)


JSON_DATA_SCHEMA = "ironmate-json-data/1"


def _json_scalar(value):
    if type(value) is tuple:
        return value[0]
    if value is not None and type(value) not in (str, bool):
        raise ValueError("expected a JSON scalar")
    return json.dumps(value, ensure_ascii=True, allow_nan=False)


def json_data_to_xml(raw, *, jsonl=False):
    """Encode strict UTF-8 JSON/JSONL as typed XML, retaining number tokens.

    One JSONL record per direct child, including scalar and array records.
    A nonempty JSONL stream is required; blank lines are errors. Neither the
    whitespace nor the string-escape spelling of the original is preserved.
    Existing XML size, depth and node limits apply. No files are written.
    """
    from .json_structure import iter_jsonl, parse_json

    if type(jsonl) is not bool or type(raw) is not bytes or len(raw) > MAX_JSON_BYTES:
        raise ValueError("expected bounded JSON bytes and a boolean jsonl mode")
    if not raw:
        raise ValueError("empty JSON record")
    # Count delimiters before allocating records: a newline-heavy bounded
    # input must not create millions of list slots before the node guard.
    count = raw.count(b"\n") + int(not raw.endswith(b"\n")) if jsonl else 1
    # Include both the document node and the root element.
    if count + 2 > MAX_NODES:
        raise ValueError("XML node limit exceeded")
    records = (iter_jsonl(BytesIO(raw), preserve_numbers=True) if jsonl
               else (parse_json(raw, preserve_numbers=True),))

    nodes = 1  # native DOM document node

    def element(name, attrs, children):
        nonlocal nodes
        nodes += 1
        if nodes > MAX_NODES:
            raise ValueError("XML node limit exceeded")
        return {"kind": "element", "name": name, "attributes": attrs, "children": children}

    def encode(value, depth):
        if depth > MAX_DEPTH:
            raise ValueError("XML nesting limit exceeded")
        if type(value) is dict:
            return element("object", {}, [
                element("member", {"key": _json_scalar(key)}, [encode(item, depth + 2)])
                for key, item in value.items()
            ])
        if type(value) is list:
            return element("array", {}, [encode(item, depth + 1) for item in value])
        return element("scalar", {"json": _json_scalar(value)}, [])

    attrs = {"schema": JSON_DATA_SCHEMA}
    if jsonl:
        attrs["count"] = str(count)
    root = element("jsonl" if jsonl else "json", attrs,
                   [encode(record, 2) for record in records])
    return structure_to_xml({"schema": SCHEMA, "children": [root]})


def xml_to_json_data(raw, *, jsonl=False):
    """Decode the explicit typed JSON XML contract, not arbitrary native XML.

    Reject unknown nodes/attributes, duplicate keys, non-finite JSON constants
    and inconsistent record counts. Use the stdlib decoder to validate all
    scalar tokens and the complete output. The small container assembly keeps
    numeric tokens exact without a lossy float conversion.
    """
    from .json_structure import parse_json

    if type(jsonl) is not bool:
        raise ValueError("jsonl mode must be a boolean")

    def elements(children):
        result = []
        for node in children:
            if node["kind"] == "element":
                result.append(node)
            elif node["kind"] != "text" or node["text"].strip(" \t\r\n"):
                raise ValueError("unexpected XML content in JSON data")
        return result

    def decode(node):
        name, attrs = node["name"], node["attributes"]
        children = elements(node["children"])
        if name == "scalar" and set(attrs) == {"json"} and not children:
            value = parse_json(attrs["json"], preserve_numbers=True)
            return _json_scalar(value)
        if name == "array" and not attrs:
            return "[" + ",".join(decode(child) for child in children) + "]"
        if name == "object" and not attrs:
            fields, seen = [], set()
            for member in children:
                if member["name"] != "member" or set(member["attributes"]) != {"key"}:
                    raise ValueError("invalid JSON object member")
                key = parse_json(member["attributes"]["key"], preserve_numbers=True)
                values = elements(member["children"])
                if type(key) is not str or key in seen or len(values) != 1:
                    raise ValueError("duplicate or invalid JSON object member")
                seen.add(key)
                fields.append(_json_scalar(key) + ":" + decode(values[0]))
            return "{" + ",".join(fields) + "}"
        raise ValueError("invalid typed JSON XML node")

    roots = elements(xml_to_structure(raw)["children"])
    if len(roots) != 1:
        raise ValueError("expected one JSON data root")
    root = roots[0]
    attrs = root["attributes"]
    records = elements(root["children"])
    expected = {"schema": JSON_DATA_SCHEMA}
    if jsonl:
        expected["count"] = str(len(records))
    if (root["name"] != ("jsonl" if jsonl else "json") or attrs != expected
            or not records or (not jsonl and len(records) != 1)):
        raise ValueError("invalid JSON data root or record count")
    lines = [decode(record) for record in records]
    for line in lines:
        parse_json(line, preserve_numbers=True)
    result = ("\n".join(lines) + "\n").encode("utf-8")
    if len(result) > MAX_JSON_BYTES:
        raise ValueError("JSON output size limit exceeded")
    return result


def main(argv=None):
    from ironlib.ironmate_cli import ToolParser, guard

    parser = ToolParser(prog="ironmate.py xml", tool="ironmate.py xml", description=__doc__)
    parser.add_argument("mode", choices=("extract", "edit", "diff", "to-json", "from-json", "to-toon", "from-toon", "to-nested", "from-nested", "profile", "inventory", "inspect-package", "mathml"))
    parser.add_argument("source", help="input file or - for stdin")
    parser.add_argument("--part", help="exact XML member of a package (not from-json, from-toon, from-nested, mathml or inspect-package)")
    parser.add_argument("--package-format", choices=("ooxml", "odf", "epub"),
                        help="package family for --part (default: ooxml)")
    parser.add_argument("--external-doctype", help="profile only: expected root of an inert external DTD")
    parser.add_argument("--fcpxml", action="store_true", help="TOON/JSON conversion: accept and emit the bare Final Cut Pro XML header")
    parser.add_argument("-o", "--output", type=Path)
    parser.add_argument("--rules", type=Path, help="edit: 📜 TOON file with rules[N]:")
    parser.add_argument("--import-source", action="append", default=[], metavar="NAME=FILE",
                        help="edit: named XML document for import rules (repeat up to eight)")
    parser.add_argument("--against", type=Path, help="diff: compare against a second XML/package file")
    parser.add_argument("--package-output", action="store_true", help="edit: write new OOXML package instead of XML part")
    parser.add_json_flag()
    args = parser.parse_args(argv)

    def work():
        package_format = args.package_format or "ooxml"
        if args.package_format is not None and args.part is None:
            raise ValueError("--package-format requires --part")
        if args.fcpxml and (args.mode not in ("to-toon", "from-toon", "to-json", "from-json")
                            or args.part is not None):
            raise ValueError("--fcpxml requires a standalone TOON or JSON conversion")
        read_structure = fcpxml_to_structure if args.fcpxml else xml_to_structure
        write_structure = structure_to_fcpxml if args.fcpxml else structure_to_xml
        if args.external_doctype is not None and args.mode != "profile":
            raise ValueError("--external-doctype requires profile")
        if args.package_output and package_format != "ooxml":
            raise ValueError("package output is only supported for OOXML")
        if (args.mode == "diff") != (args.against is not None):
            raise ValueError("--against is required for diff only")
        sources = {}
        if args.mode == "edit":
            if args.rules is None:
                raise ValueError("edit requires --rules")
            with args.rules.open("rb") as stream:
                config = stream.read(MAX_XML_BYTES + 1)
            if len(config) > MAX_XML_BYTES:
                raise ValueError("rules file exceeds size limit")
            from ironlib.json_structure import parse_toon

            rules = parse_toon(config)
            if type(rules) is not dict or set(rules) != {"rules"}:
                raise ValueError("expected a TOON document with only rules[N]:")
            rules = rules["rules"]
            if len(args.import_source) > MAX_IMPORT_SOURCES:
                raise ValueError("too many XML import sources")
            for item in args.import_source:
                name, separator, path = item.partition("=")
                if (not separator or not path or name in sources
                        or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name)):
                    raise ValueError("expected unique NAME=FILE import sources")
                with Path(path).open("rb") as stream:
                    sources[name] = stream.read(MAX_XML_BYTES + 1)
                if len(sources[name]) > MAX_XML_BYTES:
                    raise ValueError("XML import source exceeds size limit")
            if args.package_output:
                if args.part is None or args.source == "-" or args.output is None:
                    raise ValueError("package output requires --part, OOXML input and --output")
                edit_ooxml_part(args.source, args.output, args.part, rules, sources=sources)
                return 0
        elif args.rules is not None or args.package_output or args.import_source:
            raise ValueError("--rules, --package-output and --import-source require edit")
        if args.mode == "inspect-package":
            if args.part is not None or args.source == "-":
                raise ValueError("inspect-package requires an OOXML package file without --part")
            raw = None
        elif args.part is not None:
            if args.mode in ("from-json", "from-toon", "from-nested", "mathml") or args.source == "-":
                raise ValueError("--part requires a package file and an XML operation")
            raw = read_xml_package_part(args.source, args.part, package_format=package_format)
        else:
            if args.mode == "extract":
                raise ValueError("extract requires --part")
            limit = (64 * 1024 if args.mode == "mathml" else
                     MAX_JSON_BYTES if args.mode in ("from-json", "from-toon") else MAX_XML_BYTES)
            if args.source == "-":
                raw = sys.stdin.buffer.read(limit + 1)
            else:
                with open(args.source, "rb") as stream:
                    raw = stream.read(limit + 1)
            if len(raw) > limit:
                raise ValueError("input size limit exceeded")
        status = 0
        if args.mode == "inspect-package":
            report = inspect_openxml(args.source)
            status = 1 if report["issues"] else 0
            result = (json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        elif args.mode == "inventory":
            result = (json.dumps(xml_inventory(raw), ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        elif args.mode == "extract":
            result = raw
        elif args.mode == "edit":
            result = edit_xml(raw, rules, sources=sources)
        elif args.mode == "diff":
            if args.part is not None:
                other = read_xml_package_part(args.against, args.part, package_format=package_format)
            else:
                with args.against.open("rb") as stream:
                    other = stream.read(MAX_XML_BYTES + 1)
            result = (json.dumps(diff_xml(raw, other), ensure_ascii=False,
                                 separators=(",", ":")) + "\n").encode("utf-8")
        elif args.mode == "profile":
            report = xml_profile(raw, external_doctype=args.external_doctype)
            result = (json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        elif args.mode == "to-nested":
            result = xml_to_nested(raw).encode("utf-8")
        elif args.mode == "from-nested":
            result = nested_to_xml(raw.decode("utf-8"))
        elif args.mode in ("to-toon", "from-toon"):
            # 📜 The same ordered tree as to-json/from-json, written as a TOON original; structure_to_xml
            # reparses and refuses a tree that would not come back unchanged, so only round-trippable XML is written.
            from ironlib.json_structure import dump_toon, parse_toon

            result = (dump_toon(read_structure(raw)).encode("utf-8") if args.mode == "to-toon"
                      else write_structure(parse_toon(raw)))
        elif args.mode in ("mathml", "from-json"):
            from ironlib.json_structure import parse_json

            value = parse_json(raw)
            if args.mode == "mathml":
                from ironlib.mathml import formula

                result = (formula(value) + "\n").encode("utf-8")
            else:
                result = write_structure(value)
        else:
            report = read_structure(raw)
            result = (json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        if len(result) > MAX_JSON_BYTES:
            raise ValueError("output size limit exceeded")
        if args.output is None:
            sys.stdout.buffer.write(result)
        else:
            with args.output.open("xb") as stream:
                stream.write(result)
        return status

    return guard("ironmate.py xml", work, json_mode=args.json)
