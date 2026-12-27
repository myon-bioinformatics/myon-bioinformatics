"""Validate vocabularies and identities, and exchange named RDF statements."""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

__all__ = ["classes", "violations", "identity", "read_graph", "statements", "graph_json", "transfer", "turtle", "typed_graph"]


def classes(relations):
    """The classes a vocabulary names, sorted."""
    return sorted({kind for domains, range_type in relations.values() for kind in (*domains, range_type)})


def violations(graph, relations):
    """Every place ``graph`` ({"nodes": [{"id", "type"}], "edges": [{"source", "relation", "target"}]}) leaves
    the vocabulary: a node id used twice, an unknown class, an edge to a node that is not there, an unknown
    relation, a relation between the wrong classes. An empty list means the vocabulary holds for these
    nodes and edges — nothing more."""
    known, findings, nodes = set(classes(relations)), [], {}
    for index, node in enumerate(graph["nodes"]):
        if node["id"] in nodes:
            findings.append({"kind": "duplicate-node", "node": index, "detail": f"{node['id']} is listed twice"})
        nodes[node["id"]] = node
        if node["type"] not in known:
            findings.append({"kind": "unknown-class", "node": index, "detail": f"{node['id']} has class {node['type']!r}"})
    for index, edge in enumerate(graph["edges"]):
        missing = [end for end in ("source", "target") if edge[end] not in nodes]
        for end in missing:
            findings.append({"kind": "missing-reference", "edge": index, "detail": f"{end} {edge[end]} is not a known node"})
        if edge["relation"] not in relations:
            findings.append({"kind": "unknown-relation", "edge": index, "detail": f"unknown relation {edge['relation']!r}"})
        elif not missing:
            domains, range_type = relations[edge["relation"]]
            source, target = nodes[edge["source"]]["type"], nodes[edge["target"]]["type"]
            if source not in domains or target != range_type:
                findings.append({"kind": "domain-range", "edge": index,
                                 "detail": f"{edge['relation']} joins {source} → {target}, expected {' | '.join(domains)} → {range_type}"})
    return findings


def key_report(items, candidates):
    """Can an attribute set serve as the key of these entries? One verdict per candidate (a tuple of field names).

    key        : complete and unique — it may be promoted from a handle to the identity.
    repeat     : unique except for entries that are equal in every field (the same entry listed twice).
    collides   : one value names entries that differ — not an identity; ``examples`` lists some values.
    incomplete : some entry lacks a field, or there are no observations.
    Collisions take precedence over missing fields; both counts are always retained.
    Values use canonical JSON identity (including type), not their display strings.
    A verdict is about these entries only; one more entry can turn ``key`` into ``collides``.
    """
    items = list(items)
    out = {}
    for fields in candidates:
        fields = tuple(fields)
        if not fields or any(not isinstance(f, str) or not f or "+" in f for f in fields) or len(set(fields)) != len(fields):
            raise ValueError("candidates require distinct nonempty field names without '+'")
        groups, labels, missing = {}, {}, 0
        for item in items:
            if any(item.get(f) in (None, "") for f in fields):
                missing += 1
                continue
            key = tuple(json.dumps(item[f], sort_keys=True, ensure_ascii=False, allow_nan=False) for f in fields)
            labels[key] = "+".join(str(item[f]) for f in fields)
            groups.setdefault(key, []).append(json.dumps(item, sort_keys=True, ensure_ascii=False, allow_nan=False))
        repeats = sorted(k for k, v in groups.items() if len(v) > 1 and len(set(v)) == 1)
        conflicts = sorted(k for k, v in groups.items() if len(set(v)) > 1)
        verdict = "collides" if conflicts else "incomplete" if missing or not items else "repeat" if repeats else "key"
        out["+".join(fields)] = {"verdict": verdict, "distinct": len(groups), "repeats": len(repeats), "collisions": len(conflicts),
                                 "missing": missing, "examples": [labels[k] for k in (conflicts or repeats)[:5]]}
    return out


def identity(items, candidates):
    """Which attribute set may be promoted from handle to key: the first candidate, in the caller's order of
    preference, that is complete and unique over these entries (core ``key_report`` verdict ``key``).

    ``key`` is None while no candidate qualifies — the entries keep their handles and the report says why
    (collides, repeat, incomplete). One more entry can take a key away again; identity is settled last.
    """
    candidates = [tuple(fields) for fields in candidates]
    report = key_report(items, candidates)
    key = next((fields for fields in candidates if report["+".join(fields)]["verdict"] == "key"), None)
    return {"key": list(key) if key else None, "report": report}


_RDF, _RDFS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#", "http://www.w3.org/2000/01/rdf-schema#"


def _iri(text):
    """The characters an IRI may not hold (and ``%``) percent-encoded; every other letter stays readable."""
    return re.sub(r'[\x00-\x20<>"{}|\\^`%]', lambda c: "".join(f"%{byte:02X}" for byte in c[0].encode("utf-8")), text)


def turtle(graph, *, prefix="onto", vocabulary="urn:onto-terms:", resources="urn:onto:", relations=None, references=()):
    """🐢 A ``nodes``/``edges`` graph as Turtle text, standard library only; ``typed_graph`` reads it back.

    A node's id becomes ``resources`` + id, its ``name`` an rdfs:label, its ``type`` a class and its other cells literals under
    ``vocabulary``; a value that is none (null) says nothing. An edge is one triple. One that carries more than its two ends and its
    relation is written as an rdf:Statement instead, so evidence and history never turn into a timeless fact. ``relations`` (the
    vocabulary ``violations`` checks) adds the classes, domains and ranges; ``references`` names the cells whose value is another id.
    """
    def term(name):
        return f"{prefix}:{name}" if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", name) else f"<{vocabulary}{_iri(name)}>"

    def resource(identity):
        return f"<{resources}{_iri(identity)}>"

    def literal(value):
        if isinstance(value, float):
            return f'"{value!r}"^^<http://www.w3.org/2001/XMLSchema#double>'
        if isinstance(value, (list, dict)):
            return json.dumps(json.dumps(value, ensure_ascii=False, sort_keys=True), ensure_ascii=False) + "^^rdf:JSON"
        return json.dumps(value, ensure_ascii=False)

    def cells(row, skip):
        return [f"{term(key)} {resource(value) if key in references else literal(value)}" for key, value in row.items()
                if key not in skip and value is not None]

    lines = [f"@prefix {prefix}: <{vocabulary}> .", f"@prefix rdf: <{_RDF}> .", f"@prefix rdfs: <{_RDFS}> .", ""]
    if relations:
        lines += [f"{term(kind)} a rdfs:Class ." for kind in classes(relations)]
        for relation, (domains, range_type) in relations.items():
            lines.append(f"{term(relation)} a rdf:Property ; rdfs:range {term(range_type)}"
                         + (f" ; rdfs:domain {term(domains[0])}" if len(domains) == 1 else "") + " .")
    outgoing = {}
    for edge in graph["edges"]:
        outgoing.setdefault(edge["source"], []).append(edge)
    claims = []
    for node in graph["nodes"]:
        said = [f"a {term(node['type'])}"] if node.get("type") else []
        said += [f"rdfs:label {literal(node['name'])}"] if node.get("name") is not None else []
        said += cells(node, ("id", "type", "name"))
        for edge in outgoing.get(node["id"], ()):
            relation = edge.get("relation", edge.get("kind"))
            if not relation:
                raise ValueError(f"an edge from {node['id']} names no relation")
            extra = cells(edge, ("source", "target", "relation" if "relation" in edge else "kind"))
            if not extra:
                said.append(f"{term(relation)} {resource(edge['target'])}")
                continue
            digest = hashlib.sha256(json.dumps(edge, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()
            claims.append((resource("claim:" + digest), ["a rdf:Statement", f"rdf:subject {resource(edge['source'])}", f"rdf:predicate {term(relation)}",
                                                         f"rdf:object {resource(edge['target'])}", *extra]))
        claims.append((resource(node["id"]), said or ["a rdfs:Resource"]))
    lines += [f"{subject} " + " ;\n    ".join(said) + " ." for subject, said in claims]
    return "\n".join(lines) + "\n"


def typed_graph(graph, *, vocabulary="urn:onto-terms:", resources="urn:onto:"):
    """🐢 Read ``turtle``'s statements (an rdflib graph) back as ``nodes`` and ``edges``, sorted; a statement it does not write is refused."""
    from urllib.parse import unquote

    from rdflib import Literal, URIRef
    from rdflib.namespace import RDF, RDFS

    def name(term, base):
        if not isinstance(term, URIRef) or not str(term).startswith(base):
            raise ValueError(f"{term} is not under {base}")
        return unquote(str(term)[len(base):])

    def value(term):
        if term.datatype == RDF.JSON:
            return json.loads(str(term))
        found = term.toPython()
        return found if type(found) in (bool, int, float) else str(term)

    nodes, edges = [], []
    for subject in set(graph.subjects()):
        cells = {}
        for predicate, obj in graph.predicate_objects(subject):
            cells.setdefault(predicate, []).append(obj)
        kinds = cells.pop(RDF.type, [])
        if set(kinds) & {RDFS.Class, RDF.Property}:
            continue   # the vocabulary itself
        claim = kinds == [RDF.Statement]
        row = ({"source": name(cells.pop(RDF.subject)[0], resources), "relation": name(cells.pop(RDF.predicate)[0], vocabulary),
                "target": name(cells.pop(RDF.object)[0], resources)} if claim else {"id": name(subject, resources)})
        if not claim and kinds != [RDFS.Resource]:
            row["type"], = (name(kind, vocabulary) for kind in kinds)
        for predicate, objects in cells.items():
            for obj in objects:
                if len(objects) == 1 and (claim or isinstance(obj, Literal)):   # a claim has no edges of its own: its ids are ``references``
                    row["name" if predicate == RDFS.label else name(predicate, vocabulary)] = value(obj) if isinstance(obj, Literal) else name(obj, resources)
                elif not claim:
                    edges.append({"source": row["id"], "relation": name(predicate, vocabulary), "target": name(obj, resources)})
                else:
                    raise ValueError(f"{subject} says {predicate} more than once")
        (edges if claim else nodes).append(row)
    order = lambda row: json.dumps(row, sort_keys=True, ensure_ascii=False)
    return {"nodes": sorted(nodes, key=lambda row: row["id"]), "edges": sorted(edges, key=order)}


def read_graph(path):
    """Read one local RDF graph using its filename to select the syntax."""
    from rdflib import Graph

    formats = {".ttl": "turtle", ".nt": "nt", ".rdf": "xml"}
    path = Path(path)
    suffix = path.suffix.lower() or ".ttl"
    if suffix not in formats:
        raise ValueError("Supported RDF input extensions: " + ", ".join(formats))
    return Graph().parse(path, format=formats[suffix])


def _read_stdin_turtle():
    from rdflib import Graph

    stream = getattr(sys.stdin, "buffer", None)
    if stream is None:
        raise ValueError("Turtle stdin is unavailable")
    try:
        data = stream.read()
    except (OSError, ValueError) as exc:
        raise ValueError("Could not read Turtle from stdin") from exc
    try:
        return Graph().parse(data=data, format="turtle")
    except UnicodeDecodeError as exc:
        raise ValueError("Turtle on stdin must be valid UTF-8") from exc
    except SyntaxError as exc:
        raise ValueError("Invalid Turtle on stdin") from exc


def statements(graph):
    """Encode terms with their RDF datatype or language intact."""
    from rdflib import BNode, URIRef

    rows = []
    for subject, predicate, obj in graph:
        if not isinstance(subject, URIRef) or isinstance(obj, BNode):
            raise ValueError("Use stable IRIs for unnamed resources before exchange")
        rows.append(dict(subject=subject.n3(), predicate=predicate.n3(), object=obj.n3()))
    return sorted(rows, key=lambda r: (r["subject"], r["predicate"], r["object"]))


def graph_json(graph):
    """Build a portable node/relationship view of the scoped RDF statements."""
    rows = statements(graph)
    terms = sorted({row[key] for row in rows for key in ("subject", "object")})
    nodes = [{"id": term, "labels": ["OtlTerm"], "properties": {"term": term}} for term in terms]
    rels = [
        {"label": "OtlStatement", "start": {"id": row["subject"]},
         "end": {"id": row["object"]}, "properties": {"predicate": row["predicate"]}}
        for row in rows
    ]
    return {"nodes": nodes, "rels": rels}


def _statement_from_row(row):
    """Parse one stored N3 statement without normalizing literal spellings."""
    from rdflib import Graph, Literal
    from rdflib.plugins.parsers.notation3 import RDFSink, SinkParser

    class LexicalSink(RDFSink):
        statement_count = 0

        def newLiteral(self, value, datatype, language):
            return Literal(value, lang=language, datatype=datatype, normalize=False)

        def makeStatement(self, *args, **kwargs):
            self.statement_count += 1
            return super().makeStatement(*args, **kwargs)

    graph = Graph()
    sink = LexicalSink(graph)
    parser = SinkParser(sink, turtle=True)
    source = " ".join(row[key] for key in ("subject", "predicate", "object")) + " ."
    try:
        parser.loadBuf(source)
    except (SyntaxError, AssertionError) as exc:
        raise ValueError("Invalid stored RDF statement") from exc
    if sink.statement_count != 1 or len(graph) != 1:
        raise ValueError("Expected one RDF statement per database row")
    return next(iter(graph))


def _query_engine():
    """Queries and database transport are QueRyu's responsibility, not ONTO's."""
    try:
        import queryulib.graph_query as graph_query
    except ModuleNotFoundError as exc:
        if exc.name not in {"queryulib", "queryulib.graph_query"}:
            raise
        raise ModuleNotFoundError(
            "Query language execution requires QueRyu queryulib.graph_query on PYTHONPATH",
            name="queryulib",
        ) from exc
    return graph_query


def transfer(backend, scope, graph=None, *, query_engine=None):
    """Bridge ONTO's lexical RDF statements to QueRyu's query transport.

    ONTO owns RDF encoding/decoding; QueRyu owns parameterized Cypher, network
    access and query results. No graph semantics are inferred by this bridge.
    A caller with a pinned private copy may pass its query engine explicitly.
    """
    from rdflib import Graph

    rows = statements(graph) if graph is not None else None
    engine = _query_engine() if query_engine is None else query_engine
    result = engine.execute(backend, scope, rows)
    if rows is not None:
        return None
    output = Graph()
    for row in result:
        triple = _statement_from_row(row)
        if triple in output:
            raise ValueError("Duplicate database relationship for RDF triple")
        output.add(triple)
    return output


def main(argv=None, *, prog="ontautology exchange", query_engine=None):
    parser = argparse.ArgumentParser(prog=prog)
    subs = parser.add_subparsers(dest="action", required=True)
    for action in ("import", "export"):
        sub = subs.add_parser(action)
        sub.add_argument("backend", choices=("neo4j", "arcade"),help="graph database")
        sub.add_argument("scope",help="scope name that keeps these statements apart from others")
        if action == "export":
            sub.add_argument("file", nargs="?", type=Path, help="output file (default: stdout)")
            sub.add_argument("--format", choices=("ttl", "json"), help="stdout format (default: ttl)")
        else:
            sub.add_argument("file", type=Path, help=".ttl, .nt, .rdf file or - for Turtle on stdin")
    query = subs.add_parser("query")
    query.add_argument("file", type=Path, help=".ttl, .nt, .rdf file or - for Turtle on stdin")
    query.add_argument("select", help="SPARQL SELECT")
    args = parser.parse_args(argv)
    if args.action == "export":
        stdout = args.file is None or args.file == Path("-")
        if not stdout and args.format:
            parser.error("--format is for stdout; the filename selects the file format")
        fmt = (args.format or "ttl") if stdout else (args.file.suffix.lower()[1:] or "ttl")
        if fmt not in ("ttl", "json"):
            parser.error("Supported export extensions: .ttl, .json")
        graph = transfer(args.backend, args.scope, query_engine=query_engine)
        if fmt == "json":
            output = json.dumps(graph_json(graph), ensure_ascii=False, indent=2) + "\n"
        elif stdout:
            output = graph.serialize(format="turtle")
        else:
            graph.serialize(destination=args.file, format="turtle")
            return 0
        if stdout:
            sys.stdout.write(output)
        else:
            args.file.write_text(output, encoding="utf-8")
    else:
        try:
            if args.file == Path("-"):
                graph = _read_stdin_turtle()
            else:
                graph = read_graph(args.file)
        except ValueError as exc:
            parser.error(str(exc))
        if args.action == "import":
            transfer(args.backend, args.scope, graph, query_engine=query_engine)
        else:
            engine = _query_engine() if query_engine is None else query_engine
            print(engine.sparql_select(graph, args.select))
    return 0




# OWL/RDFS authoring and inspection stay in ONTO.
# Deliberately no reasoner, imports fetch, SWRL evaluator or closed-world validation.
def named_axioms(graph):
    """Read asserted *named* OWL/RDFS binary axioms from an rdflib.Graph.

    This is a bounded RDF projection, not OWL 2 DL parsing or entailment.
    Anonymous class expressions (blank nodes) cannot be represented in this
    format and raise rather than silently pretending to be complete.
    All IRI spellings survive unchanged.
    """
    from rdflib import URIRef
    from rdflib.namespace import OWL, RDFS

    predicates = {
        RDFS.subClassOf: "subClassOf",
        RDFS.subPropertyOf: "subPropertyOf",
        OWL.equivalentClass: "equivalentClass",
        OWL.disjointWith: "disjointWith",
        OWL.equivalentProperty: "equivalentProperty",
        OWL.inverseOf: "inverseOf",
        OWL.sameAs: "sameAs",
        OWL.differentFrom: "differentFrom",
    }
    axioms = []
    for predicate, kind in predicates.items():
        for subject, obj in graph.subject_objects(predicate):
            if not isinstance(subject, URIRef) or not isinstance(obj, URIRef):
                raise ValueError(f"{kind} uses an anonymous or complex OWL expression; "
                                 "named_axioms only supports named IRI endpoints")
            axioms.append({
                "kind": kind, "subject": str(subject),
                "predicate": str(predicate), "object": str(obj),
            })
    return sorted(axioms, key=lambda row: (row["subject"], row["predicate"], row["object"]))


__all__ += ["named_axioms"]
