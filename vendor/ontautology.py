"""OnTautoLogy: look across repositories as one small knowledge graph (Python 3.12+, standard library).

The name: take an ontology up to the level of a tautology. A statement starts as a guess, becomes something
seen, and only at the top is true whatever the data — a proof. The standalone core knows no repository
and fetches nothing. Generic graph cycles and key selection belong to ONTO; the installed CLI
uses its pinned sources under ontautology_shared/_onto.

1. Core — logic any such graph needs, on plain dicts and lists.
     check  reach  why  order  ladder
2. Concepts — from similar pairs (guitar ↔ bass) to the common part and what tells them apart.
     define_concepts  roundtrip_elements  concept_edges
The GitHub audit dashboard (PR audit snapshots, plan, diff, Turtle, transfers) is a use of this file and lives in
tautolib/gh_audit.py; it adds its commands to main() through ``commands`` and ``load``.

A core edge is a dict {"kind", "source", "target"} plus what the caller has:
  basis   hypothesis | derived | observed | proof   (absent means observed)
            hypothesis  a candidate nobody checked
            derived     a fixed rule over records (a name match, the same changed path)
            observed    read from a record; says nothing about what was not seen
            proof       holds for every case, seen or not — the tautology level
  lock    the record that asserts it;  observed_at  the record's own time;  anything else is carried along.
Direction: source is what is depended on, target is what must be looked at again when the source changes.
reach() walks forward (what does a change touch), why() walks back (what does a judgement rest on).

Every function is callable by name from Python, and from Node through the Python launcher (py_launch.cjs).
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import itertools
import io
import json
import math
import sys
from datetime import datetime
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

# ---------------------------------------------------------------- 1. core

BASIS = ("hypothesis", "derived", "observed", "proof")
__all__ = ["BASIS", "check", "reach", "why", "order", "ladder",
           "entailment", "evaluate_facts", "prepare_fact_evaluator", "digest", "timestamp", "parse_evidence_json", "read_evidence_input", "require_sha256", "define_concepts", "roundtrip_elements", "concept_edges", "read_concept_corpora", "parse_concept_corpora",
           "concept_view", "ConceptNames", "observed_elements", "distinguishing_element", "GuessGame", "exchange", "main"]


def digest(value):
    """👀 Watch layer, shared by every use: the identity of a record (a snapshot, an observed value) — SHA-256 of its JSON."""
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def require_sha256(value, label="SHA-256"):
    """Validate a reported SHA-256 identity without claiming to verify its source bytes."""
    if type(value) is not str or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError(f"{label} must be a 64-character lower-case SHA-256")
    return value


def parse_evidence_json(text):
    """Decode a receipt without ambiguous keys or nonfinite numbers.

    The evidence producer/adapter owns its own size and schema limits.
    """
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    def reject_constant(value):
        raise ValueError(f"nonfinite JSON value: {value}")

    def finite_float(value):
        number = float(value)
        if not math.isfinite(number):
            reject_constant(value)
        return number

    try:
        return json.loads(text, object_pairs_hook=unique,
                          parse_constant=reject_constant, parse_float=finite_float)
    except RecursionError as exc:
        raise ValueError("receipt nesting limit") from exc


def _read_json_document(path, role):
    """Read one UTF-8 JSON document without losing the observed input bytes."""
    if str(path) == "-":
        stream = getattr(sys.stdin, "buffer", sys.stdin)
        raw = stream.read()
        if isinstance(raw, str):
            raw = raw.encode("utf-8")
    else:
        raw = Path(path).read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"{role} is not utf-8") from error
    try:
        return parse_evidence_json(text), raw
    except json.JSONDecodeError as error:
        raise ValueError(f"{role} is not json") from error


def read_evidence_input(path, role):
    """Read a strict JSON document and record the SHA-256 of its original bytes."""
    value, raw = _read_json_document(path, role)
    return value, {"path": "-" if str(path) == "-" else Path(path).as_posix(),
                   "role": role, "sha256": hashlib.sha256(raw).hexdigest()}


def timestamp(value):
    """👀 Watch layer: an observation time is an ISO timestamp with a timezone; anything else is refused."""
    if not isinstance(value, str):
        raise ValueError("observed_at must be an ISO timestamp with timezone")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("observed_at must include a timezone")
    return result


def _basis(edge):
    return edge.get("basis", "observed")


def check(edges, nodes=None):
    """Findings that make a graph unsafe to walk: bad shape, unknown basis, one statement with two contents,
    and — when the known node ids are given — references to nodes that do not exist. Nothing is repaired."""
    findings, seen = [], {}
    known = None if nodes is None else set(nodes)
    for index, edge in enumerate(edges):
        if not isinstance(edge, dict) or not all(isinstance(edge.get(k), str) and edge.get(k) for k in ("kind", "source", "target")):
            findings.append({"kind": "shape", "edge": index, "detail": "an edge needs kind, source and target as non-empty strings"})
            continue
        if _basis(edge) not in BASIS:
            findings.append({"kind": "basis", "edge": index, "detail": f"unknown basis {edge['basis']!r}"})
        if known is not None:
            for end in ("source", "target"):
                if edge[end] not in known:
                    findings.append({"kind": "missing-reference", "edge": index, "detail": f"{end} {edge[end]} is not a known node"})
        # The same statement from the same record at the same time must say the same thing; another time or
        # another record is another observation and is kept beside it. Without a record there is nothing to compare.
        key = (edge["kind"], edge["source"], edge["target"], edge.get("lock"), edge.get("observed_at"))
        text = json.dumps(edge, sort_keys=True, ensure_ascii=False)
        if edge.get("lock") and seen.setdefault(key, text) != text:
            findings.append({"kind": "duplicate-id", "edge": index,
                             "detail": f"{edge['kind']} {edge['source']} → {edge['target']} is stated twice with different content"})
    return findings


def reach(edges, start, *, limit=1000):
    """What a change of the start nodes touches: breadth-first forward, no DAG assumed.

    Each row has the node, its depth, the chain that reaches it and the edge it came by. A hypothesis is
    listed under ``candidates`` and never walked through: a guess decides nothing downstream.
    """
    forward = {}
    for edge in edges:
        forward.setdefault(edge["source"], []).append(edge)
    start = list(dict.fromkeys(start))
    rows, candidates, queue = {}, {}, [(node, 0, [node]) for node in start]
    while queue and len(rows) < limit:
        node, depth, chain = queue.pop(0)
        for edge in sorted(forward.get(node, ()), key=lambda e: (e["kind"], e["target"])):
            target = edge["target"]
            if target in start or target in rows:
                continue
            if _basis(edge) == "hypothesis":
                candidates.setdefault(target, {"node": target, "from": node, "edge": edge})
                continue
            rows[target] = {"node": target, "depth": depth + 1, "via": chain + [target], "edge": edge}
            queue.append((target, depth + 1, chain + [target]))
    known = set(forward) | {edge["target"] for edge in edges}
    return {"start": start, "rows": sorted(rows.values(), key=lambda r: (r["depth"], r["node"])),
            "candidates": [candidates[k] for k in sorted(candidates) if k not in rows],
            "unknown": [node for node in start if node not in known], "truncated": bool(queue)}


def why(edges, node, *, depth=3, limit=200):
    """What a node rests on: inbound edges, breadth-first up to depth. ``weakest`` is the lowest basis on the
    way, so a chain with one guess in it is not read as proven; ``cut`` says the depth limit left edges unread."""
    inbound = {}
    for edge in edges:
        inbound.setdefault(edge["target"], []).append(edge)
    rows, seen, queue, cut = [], {node}, [(node, 0, "proof")], False
    while queue and len(rows) < limit:
        current, level, floor = queue.pop(0)
        if level >= depth:
            cut = cut or bool(inbound.get(current))
            continue
        for edge in sorted(inbound.get(current, ()), key=lambda e: (e["kind"], e["source"])):
            weakest = min(floor, _basis(edge), key=BASIS.index)
            rows.append({"depth": level + 1, "weakest": weakest, "edge": edge})
            if edge["source"] not in seen:
                seen.add(edge["source"])
                queue.append((edge["source"], level + 1, weakest))
    return {"node": node, "rows": rows[:limit], "cut": cut, "truncated": len(rows) > limit or (bool(queue) and len(rows) >= limit)}


def order(edges, *, nodes=()):
    """Batches in which the targets can be handled, sources first (graphlib); only where an order is needed.

    Pass just the edges that mean "must come before". Whatever sits on a cycle, or behind one, is ``blocked``
    and left out; everything else is still ordered, so one cycle does not stop unrelated work.
    """
    waits = {node: set() for node in nodes}
    for edge in edges:
        waits.setdefault(edge["target"], set()).add(edge["source"])
        waits.setdefault(edge["source"], set())
    cycle, blocked = None, set()
    while True:
        open_waits = {node: sorted(waits[node] - blocked) for node in sorted(waits) if node not in blocked}
        sorter = TopologicalSorter(open_waits)
        try:
            sorter.prepare()
            break
        except CycleError as error:
            cycle = cycle or list(error.args[1])
            stuck = set(error.args[1])
            blocked |= stuck | {row["node"] for row in reach([e for e in edges if e["source"] not in blocked], sorted(stuck), limit=len(waits) + 1)["rows"]}
    batches = []
    while sorter.is_active():
        ready = sorted(sorter.get_ready())
        batches.append(ready)
        sorter.done(*ready)
    return {"batches": batches, "cycle": cycle, "blocked": sorted(blocked)}


def ladder(edges):
    """How far up the graph has come: edges per basis, and per kind how many are at the proof level."""
    counts = {basis: 0 for basis in BASIS}
    kinds = {}
    for edge in edges:
        basis = _basis(edge)
        counts[basis] = counts.get(basis, 0) + 1
        entry = kinds.setdefault(edge["kind"], {"edges": 0, "proof": 0})
        entry["edges"] += 1
        entry["proof"] += basis == "proof"
    return {"edges": len(edges), "basis": counts, "kinds": dict(sorted(kinds.items()))}


# ---------------------------------------------------------------- 3. concept similarity & definition

CONCEPT_SCHEMA = "ontautology-concepts/1"


def _nonempty_str(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value


def _normalize_corpus(corpus):
    """Validate and normalize a concept-similarity corpus into sorted dicts.

    Accepts {"concepts": ..., "similar": [...]} (concepts as dict or list of objects;
    similar entries as [left, right] or {"left"/"source", "right"/"target", ...}).
    Missing concepts mentioned in ``similar`` are kept with elements=None (unobserved).
    In the dict form an object may carry ``id``: a stable concept ID that does not depend on the language
    (number + what it names, e.g. C006-salmon). Without it the name is the ID; no two concepts share one.
    """
    if not isinstance(corpus, dict):
        raise ValueError("concept corpus must be a JSON object")
    schema = corpus.get("schema")
    if schema is not None and schema != CONCEPT_SCHEMA:
        raise ValueError(f"unsupported concept schema: {schema!r}")
    raw_concepts = corpus.get("concepts", {})
    concepts, concept_meta, keyed = {}, {}, isinstance(raw_concepts, dict)
    if keyed:
        items = raw_concepts.items()
    elif isinstance(raw_concepts, list):
        items = []
        for entry in raw_concepts:
            if not isinstance(entry, dict) or "id" not in entry:
                raise ValueError("concept list entries must be objects with 'id'")
            items.append((entry["id"], entry))
    else:
        raise ValueError("concepts must be an object or a list of objects")
    for raw_name, raw_spec in items:
        name = _nonempty_str(raw_name, "concept id")
        if name in concepts:
            raise ValueError(f"duplicate concept id: {name!r}")
        if raw_spec is None:
            concepts[name] = None
            concept_meta[name] = {"basis": "hypothesis"}
        elif isinstance(raw_spec, list):
            concepts[name] = sorted({_nonempty_str(el, f"{name} element") for el in raw_spec})
            concept_meta[name] = {"basis": "observed"}
        elif isinstance(raw_spec, dict):
            basis = raw_spec.get("basis", "observed")
            if basis not in BASIS:
                raise ValueError(f"unknown basis {basis!r} for concept {name!r}")
            elems = raw_spec.get("elements")
            if elems is None:
                concepts[name] = None
            elif isinstance(elems, list):
                concepts[name] = sorted({_nonempty_str(el, f"{name} element") for el in elems})
            else:
                raise ValueError(f"elements for {name!r} must be a list or null")
            concept_meta[name] = {**{k: v for k, v in raw_spec.items() if k not in ("id", "elements")}, "basis": basis}
            if keyed and "id" in raw_spec:
                concept_meta[name]["id"] = _nonempty_str(raw_spec["id"], f"{name} id")
        else:
            raise ValueError(f"concept spec for {name!r} must be a list, object, or null")
    raw_similar = corpus.get("similar", [])
    if not isinstance(raw_similar, list):
        raise ValueError("similar must be a list")
    pairs, neighbors = [], {name: {} for name in concepts}
    for entry in raw_similar:
        if isinstance(entry, (list, tuple)) and len(entry) == 2:
            left, right, meta = entry[0], entry[1], {"basis": "observed"}
        elif isinstance(entry, dict):
            left = entry.get("left", entry.get("source"))
            right = entry.get("right", entry.get("target"))
            basis = entry.get("basis", "observed")
            if basis not in BASIS:
                raise ValueError(f"unknown basis {basis!r} in similar pair")
            meta = {**{k: v for k, v in entry.items() if k not in ("left", "right", "source", "target")}, "basis": basis}
        else:
            raise ValueError("similar entries must be [left, right] or objects with left/right or source/target")
        left = _nonempty_str(left, "similar left")
        right = _nonempty_str(right, "similar right")
        if left == right:
            raise ValueError(f"self-similarity is invalid: {left!r}")
        for end in (left, right):
            if end not in concepts:
                concepts[end] = None
                concept_meta[end] = {"basis": "hypothesis"}
                neighbors[end] = {}
        a, b = sorted((left, right))
        pairs.append({"left": a, "right": b, **meta})
        # Keep the strongest basis if the same pair is cited multiple times.
        for x, y in ((a, b), (b, a)):
            prev = neighbors[x].get(y)
            if prev is None or BASIS.index(meta["basis"]) > BASIS.index(prev):
                neighbors[x][y] = meta["basis"]
    owners = {}
    for name in concepts:
        owner = owners.setdefault(concept_meta[name].get("id", name), name)
        if owner != name:
            raise ValueError(f"concept id {concept_meta[name].get('id', name)!r} is used by both {owner!r} and {name!r}")
    return concepts, concept_meta, pairs, neighbors


def _beside(corpus, concepts, key):
    """A {concept: [element, ...]} list kept beside the observed elements, for known concepts; definitions never
    rest on it.

    maybe  elements a concept might have — links allowed to be wrong (hypotheses)
    names  the name side: how it is read, written, translated or called (読み・英名・学名・別名・同音語 …).
           Asking for a name is calling the answer, so the thing side alone defines and is asked about.
    """
    raw = corpus.get(key, {})
    if not isinstance(raw, dict):
        raise ValueError(f"{key} must be an object of concept → elements")
    found = {}
    for name, elements in raw.items():
        if name not in concepts:
            raise ValueError(f"{key} names an unknown concept: {name!r}")
        if not isinstance(elements, list):
            raise ValueError(f"{key} for {name!r} must be a list")
        found[name] = sorted({_nonempty_str(el, f"{name} {key} element") for el in elements} - set(concepts[name] or ()))
    return found


def _broader(corpus):
    """The upper layer: element → the elements one step above it (楽器 → 区分:道具 → 上位:もの), as SKOS broader.

    Definitions keep the nearest genus and never rest on it. The guessing game asks about it, so one question can
    split groups that share nothing else. A loop (an element above itself) is an input error.
    """
    raw = corpus.get("broader", {})
    if not isinstance(raw, dict):
        raise ValueError("broader must be an object of element → [upper elements]")
    found = {}
    for element, upper in raw.items():
        element = _nonempty_str(element, "broader element")
        if not isinstance(upper, list):
            raise ValueError(f"broader for {element!r} must be a list")
        found[element] = sorted({_nonempty_str(up, f"{element} broader") for up in upper})
    for element in found:
        if element in _above(found, [element]):
            raise ValueError(f"broader loops back to {element!r}")
    return found


def _above(broader, elements):
    """Every element above these, all the way up (the elements themselves only if a loop brings one back)."""
    seen, todo = set(), [up for el in elements for up in broader.get(el, ())]
    while todo:
        el = todo.pop()
        if el not in seen:
            seen.add(el)
            todo += broader.get(el, ())
    return seen


def _guess_attribute(elements, name):
    """The values an element set gives for one attribute (属性:値)."""
    return tuple(sorted(e.split(":", 1)[1] for e in elements if e.startswith(name + ":")))


class GuessGame:
    """One guessing session with a caller supplying each answer.

    The next question is a (kind, text) tuple: "element" takes a bool,
    "attribute" a tuple of values, and "name" an explicit bool confirmation.
    None skips any question. Once question is None, guess is the result.
    """

    def __init__(self, corpus, *, lies=0, sure=1, binary=False, confirm_name=False, exclude=None):
        self.concepts, _, _, _ = _normalize_corpus(corpus)
        maybe, self.broader = _beside(corpus, self.concepts, "maybe"), _broader(corpus)
        self.book, self.holders = {}, {}
        for name, elements in self.concepts.items():
            if elements is None or name == exclude:
                continue
            found = self.expanded(name)
            may = set(maybe.get(name, ()))
            self.book[name] = found, (may | _above(self.broader, may)) - found
            for side, features in enumerate(self.book[name]):
                for element in features:
                    self.holders.setdefault(element, (set(), set()))[side].add(name)
        self.attributes = {
            name: tuple({a: _guess_attribute(elements, a) for a in
                         {e.split(":", 1)[0] for e in elements if ":" in e}} for elements in sides)
            for name, sides in self.book.items()
        } if not binary else {}
        self.lies, self.sure = lies, sure
        self.binary, self.confirm_name = binary, confirm_name
        self.strikes = dict.fromkeys(self.book, 0)
        self.missed = {name: [] for name in self.book}
        self.asked, self.log = set(), []
        self.candidates = sorted(self.book)
        self.estimate = math.ceil(math.log2(len(self.book))) if self.book else 0
        self.confidence = 0.0
        self.guess = self.question = self._candidate = None
        self._checks = []
        self._advance()

    def expanded(self, name):
        elements = self.concepts.get(name)
        if elements is None:
            raise ValueError(f"unknown or unobserved concept: {name!r}")
        return set(elements) | _above(self.broader, elements)

    def _attribute(self, name, side, question):
        return self.attributes[name][side].get(question, ())

    def _split(self):
        live, options = set(self.candidates), []
        for question in {e for n in live for side in self.book[n] for e in side} - self.asked:
            has, may = self.holders[question]
            yes, no = len(live & (has | may)), len(live) - len(live & (has - may))
            if yes < len(live) and no < len(live):
                options.append((max(yes, no), "element", question))
        if not self.binary:
            # Count populated answers once. All remaining candidates give the empty tuple.
            groups_by_question = {}
            for name in live:
                for question, answer in self.attributes[name][0].items():
                    if question not in self.asked:
                        groups = groups_by_question.setdefault(question, {})
                        groups[answer] = groups.get(answer, 0) + 1
            for question, groups in groups_by_question.items():
                missing = len(live) - sum(groups.values())
                if missing or len(groups) > 1:
                    options.append((max(missing, max(groups.values())), "attribute", question))
        return min(options)[1:] if options else None

    def _sharers(self, candidate, kind, question):
        if kind == "element":
            return sum((question in found) == (question in self.book[candidate][0])
                       for found, _ in self.book.values())
        expected = self._attribute(candidate, 0, question)
        return sum(self._attribute(name, 0, question) == expected for name in self.book)

    def _weight(self, kind, question):
        size = len(self.book)
        return math.log2(size / self._sharers(self._candidate, kind, question)) / math.log2(size) if size > 1 else 1.0

    def _advance(self):
        self.question = None
        if self._candidate is None:
            if len(self.candidates) > 1:
                self.question = self._split()
                if self.question is not None:
                    return
            if not self.candidates:
                return
            fewest = min(self.strikes[n] for n in self.candidates)
            best = [n for n in self.candidates if self.strikes[n] == fewest]
            if len(best) != 1:
                return
            self._candidate = best[0]
            self.confidence = -sum(self._weight(kind, q) for kind, q in self.missed[self._candidate])
            features = self.book[self._candidate][0]
            checks = [("element", e) for e in features if self.binary or ":" not in e]
            if not self.binary:
                checks += [("attribute", a) for a in self.attributes[self._candidate][0]]
            self._checks = sorted(
                (self._sharers(self._candidate, kind, q), kind, q)
                for kind, q in checks if q not in self.asked
            )
        if self._candidate not in self.candidates:
            return
        if self.confidence < self.sure and self._checks:
            self.question = self._checks.pop(0)[1:]
        elif self.confidence >= self.sure or self.confidence >= 0:
            if self.confirm_name:
                self.question = "name", self._candidate
            else:
                self.guess = self._candidate

    def answer(self, value):
        """Record one answer and advance to the next question or result."""
        if self.question is None:
            raise ValueError("the guessing game has ended")
        kind, question = self.question
        if kind == "name":
            self.log.append({"ask": question, "answer": value, "left": int(value is True), "identity": True})
            if value is True:
                self.guess = question
            self.question = None
            return

        self.asked.add(question)
        against = []
        if value is not None:
            if kind == "element":
                against = [name for name, (found, may) in self.book.items()
                           if question not in may and (question in found) != value]
            else:
                against = [name for name in self.book if not self._attribute(name, 1, question)
                           and self._attribute(name, 0, question) != value]
        for name in against:
            self.strikes[name] += 1
            self.missed[name].append((kind, question))
        self.candidates = [name for name in self.candidates if self.strikes[name] <= self.lies]
        row = {"ask": f"{question}:?" if kind == "attribute" else question,
               "answer": list(value) if kind == "attribute" and value is not None else value,
               "left": len(self.candidates)}
        if self._candidate is not None:
            row["confirm"] = True
            if value is not None:
                weight = self._weight(kind, question)
                self.confidence += -weight if self._candidate in against else weight
        self.log.append(row)
        self._advance()

    def play(self, target, *, forget=()):
        """Supply corpus-backed answers for the CLI simulation."""
        truth = self.expanded(target) - set(forget)
        while self.question is not None:
            kind, question = self.question
            if kind == "name":
                value = target == question
            elif kind == "attribute":
                value = _guess_attribute(truth, question)
            else:
                value = question in truth
            self.answer(value)


def _minimal_hitting_sets(requirements, *, max_keys=5, max_key_size=5):
    """Minimal subsets of elements that intersect every non-empty difference set."""
    if not requirements:
        return [[]]
    reduced = []
    for req in sorted({frozenset(r) for r in requirements}, key=lambda r: (len(r), sorted(r))):
        if not any(kept <= req for kept in reduced):
            reduced.append(req)
    max_size = min(max_key_size, len({el for req in reduced for el in req}))
    found = []
    for target_size in range(1, max_size + 1):
        seen_states = set()

        def search(chosen, uncovered):
            if len(found) >= max_keys:
                return
            state = frozenset(chosen)
            if state in seen_states:
                return
            seen_states.add(state)
            if not uncovered:
                found.append(sorted(chosen))
                return
            if len(chosen) >= target_size:
                return
            pivot = min(uncovered, key=lambda r: (len(r), sorted(r)))
            for el in sorted(pivot):
                nxt = chosen | {el}
                if any(frozenset(prev) <= nxt for prev in found):
                    continue
                search(nxt, [r for r in uncovered if el not in r])
                if len(found) >= max_keys:
                    return

        search(set(), reduced)
        if len(found) >= max_keys:
            break
    return found


def _element_sets(concepts):
    return {name: None if elems is None else set(elems) for name, elems in sorted(concepts.items())}


def roundtrip_elements(corpus, elements):
    """Reverse lookup (TalkCompress-style roundtrip): which observed concepts contain all ``elements``?"""
    concepts, _, _, _ = _normalize_corpus(corpus)
    return _roundtrip_elements(_element_sets(concepts), elements)


def _roundtrip_elements(element_sets, elements):
    if not isinstance(elements, (list, tuple, set)):
        raise ValueError("elements must be a list")
    query = sorted({_nonempty_str(el, "element") for el in elements})
    qset = set(query)
    matched = [name for name, elems in element_sets.items() if elems is not None and qset <= elems]
    unobserved = [name for name, elems in element_sets.items() if elems is None]
    verdict = "unique" if len(matched) == 1 else "collides" if len(matched) > 1 else "empty"
    return {"schema": "ontautology-roundtrip/1", "query": query, "verdict": verdict,
            "matched": matched, "unobserved": unobserved}


def define_concepts(corpus, targets=None, *, max_keys=5, max_key_size=5):
    """Derive genus (common elements across similar pairs) and differentia (minimal distinguishing keys)."""
    normalized = _normalize_corpus(corpus)
    return _define_concepts(normalized, _element_sets(normalized[0]), targets,
                            max_keys=max_keys, max_key_size=max_key_size)


def _define_concepts(normalized, element_sets, targets, *, max_keys=5, max_key_size=5):
    concepts, _, pairs, neighbors = normalized
    all_names = list(element_sets)
    if targets:
        requested = list(dict.fromkeys(_nonempty_str(t, "target concept") for t in targets))
        unknown = [t for t in requested if t not in concepts]
        selected = [t for t in requested if t in concepts]
    else:
        unknown = []
        selected = all_names
    observed_names = [name for name in all_names if concepts[name] is not None]
    results = {}
    for name in selected:
        elems = concepts[name]
        sim_map = neighbors[name]
        sim_names = sorted(sim_map)
        if elems is None:
            results[name] = {
                "elements_observed": False,
                "elements": None,
                "similar": sim_names,
                "status": "incomplete",
                "basis": "hypothesis",
                "genus": {"all_common": [], "by_similar": {}, "support": []},
                "differentia": {"vs_similar": {}, "minimal_keys": [], "unavoidable_collisions": []},
                "definition": {"genus": [], "differentia": [], "elements": [],
                               "roundtrip": {"verdict": "incomplete", "matched": []}},
            }
            continue
        elem_set = element_sets[name]
        obs_sim = [s for s in sim_names if concepts[s] is not None]
        unobs_sim = [s for s in sim_names if concepts[s] is None]
        by_similar, vs_similar = {}, {}
        for s in obs_sim:
            s_set = element_sets[s]
            common = sorted(elem_set & s_set)
            only_target = sorted(elem_set - s_set)
            only_similar = sorted(s_set - elem_set)
            by_similar[s] = {"common": common, "basis": sim_map[s]}
            vs_similar[s] = {"only_target": only_target, "only_similar": only_similar}
        all_common = sorted(elem_set.intersection(*(element_sets[s] for s in obs_sim))) if obs_sim else []
        cluster = [name] + obs_sim
        support = [{"element": el, "count": sum(el in element_sets[c] for c in cluster), "of": len(cluster)}
                   for el in elems]
        support.sort(key=lambda row: (-row["count"], row["element"]))
        reqs, collisions = [], []
        for other in observed_names:
            if other == name:
                continue
            diff = elem_set - element_sets[other]
            if not diff:
                collisions.append(other)
            else:
                reqs.append(diff)
        minimal_keys = [] if collisions else _minimal_hitting_sets(reqs, max_keys=max_keys, max_key_size=max_key_size)
        primary_diff = minimal_keys[0] if minimal_keys else []
        def_elements = sorted(set(all_common) | set(primary_diff)) if primary_diff else elems
        rt = _roundtrip_elements(element_sets, def_elements)
        if collisions:
            status, basis = "collides", "hypothesis"
        elif unobs_sim:
            status, basis = "incomplete", "hypothesis"
        elif not obs_sim:
            status, basis = ("unique_uncontrasted" if rt["verdict"] == "unique" else "incomplete"), "hypothesis"
        elif not minimal_keys:
            status, basis = "incomplete", "hypothesis"
        else:
            sim_bases = {sim_map[s] for s in obs_sim}
            status = "unique"
            basis = "hypothesis" if sim_bases == {"hypothesis"} else "derived"
        results[name] = {
            "elements_observed": True,
            "elements": elems,
            "similar": sim_names,
            "unobserved_similar": unobs_sim,
            "status": status,
            "basis": basis,
            "genus": {"all_common": all_common, "by_similar": by_similar, "support": support},
            "differentia": {"vs_similar": vs_similar, "minimal_keys": minimal_keys, "unavoidable_collisions": collisions},
            "definition": {"genus": all_common, "differentia": primary_diff, "elements": def_elements,
                           "roundtrip": {"verdict": rt["verdict"], "matched": rt["matched"]}},
        }
    return {"schema": CONCEPT_SCHEMA, "similar_pairs": len(pairs),
            "concepts": results, "unknown": unknown}


def concept_edges(corpus):
    """Project a concept-similarity corpus onto core edges for check / reach / why / cycles / ladder.

    The watch layer is the one phase 1 uses: the corpus is one Snapshot (the digest of its normalized content, so
    the order of the input does not change it) and every concept whose elements were seen gets one Observation
    (``observes`` the concept, ``derived_from`` the snapshot). Each element edge names that observation as its
    ``lock``. An unobserved concept (elements null) has no observation. ``captured_at``, when given, is the time.
    ``maybe`` elements (links allowed to be wrong) become hasElement edges at the hypothesis level; nothing
    observed them, so their ``lock`` is the snapshot that wrote them down. ``names`` become Name nodes with an
    observed hasName edge (the name side: read, written, translated, called), locked like the elements.
    A concept with a stable ``id`` is the node ``concept:<id>`` (its name stays the node's ``name``); one
    without it is ``concept:<name>`` as before. ``broader`` (the upper layer) becomes ``narrower`` edges from
    the upper element down to the one below it, so ``reach`` from 上位:もの touches everything under it.
    """
    concepts, concept_meta, pairs, _ = _normalize_corpus(corpus)
    maybe, called, broader = _beside(corpus, concepts, "maybe"), _beside(corpus, concepts, "names"), _broader(corpus)
    defined = define_concepts(corpus)
    seen_at = corpus.get("captured_at")
    if seen_at is not None:
        timestamp(seen_at)
    when = {"observed_at": seen_at} if seen_at else {}
    ids = {name: meta["id"] for name, meta in concept_meta.items() if "id" in meta}
    snapshot = digest({"concepts": concepts, "similar": sorted(pairs, key=digest), **({"names": called} if called else {}),
                       **({"ids": ids} if ids else {}), **({"broader": broader} if broader else {})})
    sid = "snapshot:" + snapshot
    node_of = {name: f"concept:{concept_meta[name].get('id', name)}" for name in concepts}  # a stable ID, else the name
    nodes, edges = {sid: {"id": sid, "type": "Snapshot", **({"captured_at": seen_at} if seen_at else {})}}, []
    for name in sorted(concepts):
        cid = node_of[name]
        nodes[cid] = {"id": cid, "type": "Concept", "name": name,
                      "elements_observed": concepts[name] is not None}
        if concepts[name] is not None:
            oid = f"observation:{snapshot}:{cid}"
            nodes[oid] = {"id": oid, "type": "Observation", "snapshot": sid, **when}
            edges.append({"kind": "observes", "source": oid, "target": cid, "basis": "observed", **when})
            edges.append({"kind": "derived_from", "source": oid, "target": sid, "basis": "observed", **when})
            c_basis = concept_meta[name]["basis"]
            for el in concepts[name]:
                eid = f"elem:{el}"
                nodes.setdefault(eid, {"id": eid, "type": "Element", "name": el})
                edges.append({"kind": "hasElement", "source": eid, "target": cid, "basis": c_basis, "lock": oid, **when})
        for el in maybe.get(name, ()):  # 🤷 a link allowed to be wrong: walked by nothing, decides nothing
            eid = f"elem:{el}"
            nodes.setdefault(eid, {"id": eid, "type": "Element", "name": el})
            edges.append({"kind": "hasElement", "source": eid, "target": cid, "basis": "hypothesis", "maybe": True, "lock": sid, **when})
        for el in called.get(name, ()):  # 🏷️ the name side: how it is read, written, translated or called
            nid = f"name:{el}"
            nodes.setdefault(nid, {"id": nid, "type": "Name", "name": el})
            lock = f"observation:{snapshot}:{cid}" if concepts[name] is not None else sid
            edges.append({"kind": "hasName", "source": nid, "target": cid, "basis": "observed", "lock": lock, **when})
        info = defined["concepts"][name]
        for el in info["definition"]["genus"]:
            eid = f"elem:{el}"
            nodes.setdefault(eid, {"id": eid, "type": "Element", "name": el})
            edges.append({"kind": "genusElement", "source": eid, "target": cid, "basis": info["basis"]})
        for el in info["definition"]["differentia"]:
            eid = f"elem:{el}"
            nodes.setdefault(eid, {"id": eid, "type": "Element", "name": el})
            edges.append({"kind": "differentiaElement", "source": eid, "target": cid, "basis": info["basis"]})
    for element, upper in sorted(broader.items()):  # 🪜 the upper layer, written down by the corpus
        for up in upper:
            for el in (element, up):
                nodes.setdefault(f"elem:{el}", {"id": f"elem:{el}", "type": "Element", "name": el})
            edges.append({"kind": "narrower", "source": f"elem:{up}", "target": f"elem:{element}", "basis": "observed", "lock": sid, **when})
    for pair in pairs:
        a, b = node_of[pair["left"]], node_of[pair["right"]]
        extra = {k: v for k, v in pair.items() if k not in ("left", "right")}
        edges.append({"kind": "similarTo", "source": a, "target": b, **extra})
        edges.append({"kind": "similarTo", "source": b, "target": a, **extra})
    return {"schema": "ontautology-concept-graph/1",
            "nodes": [nodes[k] for k in sorted(nodes)],
            "edges": edges}


# ---------------------------------------------------------------- command line

def _read_concept_lines(stream):
    """Validate ledger envelopes without changing the independent documents."""
    corpora = {}
    for number, line in enumerate(stream, 1):
        row = parse_evidence_json(line)
        if not isinstance(row, dict) or row.keys() != {"id", "document"}:
            raise ValueError(f"concept ledger line {number}: expected id and document")
        ident, document = row["id"], row["document"]
        if (not isinstance(ident, str) or not ident or "#" in ident
                or any(c.isspace() for c in ident)):
            raise ValueError(f"concept ledger line {number}: invalid corpus id")
        if ident in corpora:
            raise ValueError(f"concept ledger line {number}: duplicate corpus id {ident}")
        if not isinstance(document, dict) or document.get("schema") != CONCEPT_SCHEMA:
            raise ValueError(f"concept ledger line {number}: invalid concept schema")
        corpora[ident] = document
    if not corpora:
        raise ValueError("empty concept ledger")
    return corpora


def parse_concept_corpora(text):
    """Parse an already-fetched JSONL ledger without writing a temporary file."""
    return _read_concept_lines(io.StringIO(text, newline=None))


def read_concept_corpora(path):
    """Read a UTF-8 JSONL concept ledger, preserving each independent corpus."""
    with Path(path).open(encoding="utf-8") as stream:
        return _read_concept_lines(stream)


def concept_view(corpora):
    """Build an explicit, independent cross-corpus view for lookup and games.

    Keep the originals (including sources and observations) intact. This is
    not an identity merge: refuse overlapping concept names or conflicting
    metadata rather than deciding that two independent observations agree.
    """
    view = {"schema": CONCEPT_SCHEMA, "concepts": {}, "similar": [],
            "names": {}, "name_basis": {}, "maybe": {}, "broader": {}}
    for ident, document in corpora.items():
        if not isinstance(document, dict) or document.get("schema") != CONCEPT_SCHEMA:
            raise ValueError(f"invalid concept schema in {ident}")
        concepts = document.get("concepts")
        if not isinstance(concepts, dict):
            raise ValueError(f"concepts must be an object in {ident}")
        if view["concepts"].keys() & concepts.keys():
            raise ValueError(f"overlapping concept names in {ident}")
        view["concepts"].update(concepts)
        similar = document.get("similar", [])
        if not isinstance(similar, list):
            raise ValueError(f"similar must be a list in {ident}")
        view["similar"].extend(similar)
        for field in ("names", "name_basis", "maybe", "broader"):
            values = document.get(field, {})
            if not isinstance(values, dict):
                raise ValueError(f"{field} must be an object in {ident}")
            for name, value in values.items():
                if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
                    raise ValueError(f"{field} must contain lists of nonempty strings in {ident}")
                if field in ("names", "maybe") and name not in concepts:
                    raise ValueError(f"{field} names an unknown concept in {ident}: {name}")
                if name in view[field] and view[field][name] != value:
                    raise ValueError(f"conflicting {field} for {name} in {ident}")
                view[field][name] = value
    normalized, _, _, _ = _normalize_corpus(view)
    _beside(view, normalized, "names")
    _beside(view, normalized, "maybe")
    _broader(view)
    return deepcopy(view)


# Name lookup is separate from the concept's observed elements and relations.
class ConceptNames:
    """Index spellings/readings and ranked alias claims, not identity proofs.

    A canonical name outranks aliases; equal-ranked claims remain ambiguous.
    A basis is only a claim about a name, never a similarity or alliance edge.
    """

    @staticmethod
    def key(word):
        return word.replace("\ufe0f", "").strip().casefold()

    def __init__(self, corpus):
        self._names = corpus.get("names", {})
        self.claims = {}
        for name in corpus.get("concepts", {}):
            self.claims.setdefault(self.key(name), []).append((name, "", -1))
        own = set(self.claims)
        for concept, names in self._names.items():
            if concept not in corpus.get("concepts", {}):
                continue
            for full, _, alias in (name.partition(":") for name in names):
                kind, _, basis = full.partition("/")
                key = self.key(alias)
                if not key or key in own or not (kind.endswith(("名", "称")) or kind == "読み"):
                    continue
                claims = self.claims.setdefault(key, [])
                if any(c == concept for c, _, _ in claims):
                    continue
                order = corpus.get("name_basis", {}).get(kind, [])
                rank = (order.index(basis) if basis in order else len(order)) if basis else -1
                claims.append((concept, basis, rank))
        for claims in self.claims.values():
            claims.sort(key=lambda claim: claim[2])

    def lookup(self, word):
        return self.claims.get(self.key(word), [])

    @staticmethod
    def winner(claims):
        """Return the sole strongest claimant, or None for no claim/a tie."""
        if not claims:
            return None
        strongest = min(rank for _, _, rank in claims)
        best = [name for name, _, rank in claims if rank == strongest]
        return best[0] if len(best) == 1 else None

    def preferred(self, concept, kind):
        """Choose a label of the requested kind; prefer uniquely held labels."""
        marks = []
        for full, _, alias in (name.partition(":") for name in self._names.get(concept, [])):
            if full.partition("/")[0] != kind:
                continue
            claims = self.lookup(alias)
            for name, _, rank in claims:
                if name == concept:
                    marks.append((rank, alias.strip(), claims))
                    break
        marks.sort(key=lambda mark: mark[0])
        return next((alias for _, alias, claims in marks if self.winner(claims) == concept),
                    marks[0][1] if marks else "")


def observed_elements(corpus):
    """All directly observed elements (never aliases or inferred relations)."""
    concepts, _, _, _ = _normalize_corpus(corpus)
    return sorted({element for elements in concepts.values() for element in elements or ()})


def distinguishing_element(corpus, names, asked=()):
    """Choose the most balanced direct yes/no split, excluding asked elements."""
    concepts, _, _, _ = _normalize_corpus(corpus)
    selected = [set(concepts[name] or ()) for name in dict.fromkeys(names)]
    counts = {}
    for elements in selected:
        for element in elements:
            counts[element] = counts.get(element, 0) + 1
    excluded = set(asked)
    useful = [element for element, count in counts.items()
              if 0 < count < len(selected) and element not in excluded]
    return min(useful, key=lambda e: (abs(2 * counts[e] - len(selected)), e), default=None)


def _read_json(path):
    """Read one JSON document, stdin, or an explicit .jsonl#corpus-id selection."""
    text = str(path)
    if text == "-":
        return _read_json_document(path, "input")[0]
    filename, separator, ident = text.rpartition("#")
    if separator and Path(filename).suffix.lower() == ".jsonl":
        corpora = read_concept_corpora(filename)
        if ident not in corpora:
            raise ValueError(f"unknown corpus id: {ident!r}")
        return corpora[ident]
    if Path(path).suffix.lower() == ".jsonl":
        raise ValueError("select a concept ledger row with .jsonl#corpus-id")
    return _read_json_document(path, "input")[0]


def _load(path, load=None):
    """(data, core edges, node ids or None) from a file: what ``load`` knows first, then a concept corpus, then a
    plain {"edges": [...], "nodes": [...]} file."""
    data = _read_json(path)
    found = load(data) if load else None
    if found:
        return found
    if data.get("schema") == CONCEPT_SCHEMA or ("concepts" in data and "similar" in data and "edges" not in data):
        projected = concept_edges(data)
        return data, projected["edges"], [node["id"] for node in projected["nodes"]]
    nodes = data.get("nodes")
    if nodes is not None:
        if type(nodes) is not list:
            raise ValueError("nodes must be a list")
        # ONTO's shared graph contract carries node metadata in objects.
        # The core algorithms only require the explicit identities.
        nodes = [node.get("id") if isinstance(node, dict) else node for node in nodes]
        if any(not isinstance(node, str) or not node for node in nodes):
            raise ValueError("each node requires a nonempty string identity")
        if len(nodes) != len(set(nodes)):
            raise ValueError("duplicate node identity")
    return data, data["edges"], nodes


OPS = {"AND": all, "OR": any, "NAND": lambda v: not all(v), "NOR": lambda v: not any(v), "NOT": lambda v: not v[0]}


def _operator(rule):
    if (not isinstance(rule, (list, tuple)) or not rule or not isinstance(rule[0], str)
            or rule[0] not in OPS or (rule[0] == "NOT" and len(rule) != 2)):
        raise ValueError(f"a rule is a feature name or [AND|OR|NOT|NAND|NOR, rule, ...]: {rule!r}")
    return rule[0]


def holds(rule, elements):
    """Does rule hold for a set of elements? Empty AND is true and empty OR is false."""
    if isinstance(rule, str):
        return rule in elements
    return OPS[_operator(rule)]([holds(part, elements) for part in rule[1:]])


def atoms(rule):
    """The feature names a valid rule mentions, sorted."""
    if isinstance(rule, str):
        return [rule]
    _operator(rule)
    return sorted({name for part in rule[1:] for name in atoms(part)})


def _assignments(names, limit):
    if len(names) > limit:
        raise ValueError(f"{len(names)} features exceed the truth-table limit {limit}")
    for bits in itertools.product((False, True), repeat=len(names)):
        yield {name for name, bit in zip(names, bits) if bit}


def evaluate_facts(rule, facts, *, partial=True, limit=16):
    """Evaluate one rule against attributed Boolean facts, without I/O.

    Absent, null and non-Boolean observations are unknown, not false.
    With partial=True, reuse the exact truth-table completions to decide
    a rule only if all completions agree (including repeated atoms).
    Missing names are retained even for a determined verdict. No claim
    about unobserved facts or the completeness of their source is made.
    """
    if not isinstance(facts, dict):
        raise ValueError("facts must be an object")
    _fact_options(partial, limit)
    return _fact_verdict(rule, atoms(rule), facts, partial, limit)


def _fact_options(partial, limit):
    if type(partial) is not bool or type(limit) is not int or not 0 <= limit <= 16:
        raise ValueError("partial must be Boolean and limit must be in [0,16]")


def prepare_fact_evaluator(rule):
    """Prepare one rule for a batch of independent Boolean fact observations.

    Snapshot the rule and extract its names once. Each call still decides its
    own options, missing facts and completions; no verdicts or observations
    are cached. Options are validated at evaluation, not preparation.
    """
    snapshot = deepcopy(rule)
    names = atoms(snapshot)

    def evaluate(facts, *, partial=True, limit=16):
        if not isinstance(facts, dict):
            raise ValueError("facts must be an object")
        _fact_options(partial, limit)
        return _fact_verdict(snapshot, names, facts, partial, limit)

    return evaluate


def _fact_verdict(rule, names, facts, partial, limit):
    missing = [name for name in names if type(facts.get(name)) is not bool]
    present = {name for name in names if facts.get(name) is True}
    if not missing:
        verdict = "holds" if holds(rule, present) else "violated"
    elif not partial:
        verdict = "unknown"
    else:
        outcomes = set()
        for completion in _assignments(missing, limit):
            outcomes.add(holds(rule, present | completion))
            if len(outcomes) == 2:
                break
        verdict = ("unknown" if len(outcomes) != 1 else
                   "holds" if True in outcomes else "violated")
    return {"verdict": verdict, "missing": missing}


def classify(rule, *, limit=16):
    """Classify a propositional rule and return the first witness of each attainable truth value."""
    names = atoms(rule)
    witnesses = {True: None, False: None}
    for present in _assignments(names, limit):
        value = holds(rule, present)
        if witnesses[value] is None:
            witnesses[value] = sorted(present)
        if witnesses[True] is not None and witnesses[False] is not None:
            break
    if witnesses[False] is None:
        verdict = "tautology"
    elif witnesses[True] is None:
        verdict = "contradiction"
    else:
        verdict = "contingent"
    return {"verdict": verdict, "atoms": names, "true_witness": witnesses[True], "false_witness": witnesses[False]}


def entailment(premises, conclusion, *, limit=16):
    """Check a propositional consequence, distinguishing inconsistent premises from a usable proof."""
    if not isinstance(premises, (list, tuple)):
        raise ValueError("premises must be a list of rules")
    assumption = ["AND", *premises]
    names = sorted(set(atoms(assumption)) | set(atoms(conclusion)))
    consistent = False
    for present in _assignments(names, limit):
        if holds(assumption, present):
            consistent = True
            if not holds(conclusion, present):
                return {"verdict": "counterexample", "atoms": names, "counterexample": sorted(present)}
    verdict = "entailed" if consistent else "inconsistent-premises"
    return {"verdict": verdict, "atoms": names, "counterexample": None}


def exchange(backend, scope, graph=None):
    """Import an RDFLib graph, or export a scope as an RDFLib graph (exchange extra)."""
    from ontautology_shared._onto import graph_query, ontology
    return ontology.transfer(backend, scope, graph, query_engine=graph_query)


def main(argv=None, *, commands=(), load=None):
    """0 = answered, 1 = input error, 2 = answered and something needs a look (findings, a cycle, blocked or unknown).

    A use of the core (tautolib/gh_audit.py) passes ``commands`` — (name, help, add_arguments(parser), run(args) →
    (answer, needs_a_look)) — and ``load(data)`` → (data, edges, node ids) or None for its own files, so the
    core commands read those files too and there is one command line, one stdin rule and one set of exit codes.
    """
    args_in = sys.argv[1:] if argv is None else argv
    if args_in[:1] == ["exchange"]:
        try:
            from ontautology_shared._onto import graph_query, ontology
            return ontology.main(args_in[1:], query_engine=graph_query)
        except ModuleNotFoundError as error:
            print(f"Install ontautology[exchange] for graph exchange ({error})", file=sys.stderr)
            return 1
    parser = argparse.ArgumentParser(description="🧪 check · 💥 reach · 🔎 why · 🔁 cycles · 🪜 order / ladder · 🔑 keys · 🧩 define / roundtrip · exchange · mermaid · entails"
                                     + (" · graph" if not commands else "")
                                     + "".join(f" · {name}" for name, *_ in commands))
    sub = parser.add_subparsers(dest="command", required=True)
    graph_input = "graph JSON, concept corpus, .jsonl#corpus-id, or - for stdin"
    corpus_input = "concept corpus JSON, .jsonl#corpus-id, or - for stdin"
    for name, text in (("check", "shape, references, basis, duplicates"), ("ladder", "edges per basis")):
        sub.add_parser(name, help=text).add_argument("graph", type=Path,help=graph_input)
    for name, text, terms in (("reach", "what a change of these nodes touches", "node ids"), ("why", "what these nodes rest on", "node ids"),
                              ("order", "batches, sources first", "edge kinds that mean 'before' (default: all)"),
                              ("cycles", "representative cycles", "edge kinds to look at (default: all)"),
                              ("keys", 'can these field sets be the key of "items"', "field sets like id+run"),
                              ("define", "derive genus + differentia definitions from similar concept pairs", "concept names (default: all)"),
                              ("roundtrip", "reverse-lookup concepts that satisfy all given elements", "elements")):
        add = sub.add_parser(name, help=text)
        add.add_argument("graph", type=Path, help=(
            corpus_input if name in ("define", "roundtrip")
            else 'graph JSON with "items"' if name == "keys"
            else graph_input))
        add.add_argument("terms", nargs="*" if name in ("order", "cycles", "define") else "+", help=terms)
    sub.add_parser("exchange", help="import/export named RDF statements and query RDF files (optional exchange extra)")
    mermaid = sub.add_parser("mermaid", help="render an ONTO graph or OTL concept corpus as Mermaid Markdown")
    mermaid.add_argument("file", type=Path, help=".json, .jsonl#corpus-id, .ttl, .nt, .rdf or - for stdin")
    mermaid.add_argument("--focus", help="show only this node and its immediate neighbours")
    consequence = sub.add_parser("entails", help="check whether a conclusion follows from propositional premises")
    consequence.add_argument("input", type=Path, help="JSON with premises and conclusion, or - for stdin")
    consequence.add_argument("--ttl", action="store_true", help="write a scoped RDF result (exchange extra)")
    extra = {}
    for name, text, arguments, run in commands:
        arguments(sub.add_parser(name, help=text))
        extra[name] = run
    graph_parsers = ()
    if not commands:
        graph_parser = sub.add_parser("graph", help="graph evidence: collapse, basis, cycle, transitive, spof, cover, near, lag")
        if args_in[:1] == ["graph"]:
            try:
                from tautolib import ontautology_graphs
            except ImportError as error:
                print(f"ontautology: {error}", file=sys.stderr)
                return 1
            graph_parsers = ontautology_graphs.register_commands(graph_parser)
    for command in [*(parser for name, parser in sub.choices.items() if name != "graph"), *graph_parsers]:
        command.add_argument("-o", "--output", type=Path, help="write here instead of stdout")
    args = parser.parse_args(argv)
    try:
        paths = [p for key, value in vars(args).items() if key != "output" for p in (value if isinstance(value, list) else [value])]
        if sum(isinstance(p, Path) and str(p) == "-" for p in paths) > 1:
            raise ValueError("stdin '-' may be used only once per command")
        look = False
        if args.command in extra:
            answer, look = extra[args.command](args)
        elif args.command == "graph":
            answer = ontautology_graphs.execute(args, read_evidence_input)
        elif args.command == "mermaid":
            from ontautology_shared._onto import knowledgegraph
            if args.file.suffix.lower() == ".json" or ".jsonl#" in str(args.file) or str(args.file) == "-":
                data = _read_json(args.file)
                if data.get("schema") == CONCEPT_SCHEMA:
                    data = concept_edges(data)
                answer = knowledgegraph.graph_mermaid(data, focus=args.focus)
            else:
                from ontautology_shared._onto.ontology import read_graph
                answer = knowledgegraph.rdf_graph_mermaid(read_graph(args.file), focus=args.focus)
        elif args.command == "entails":
            data = _read_json(args.input)
            answer = entailment(data["premises"], data["conclusion"])
            look = answer["verdict"] != "entailed"
            if args.ttl:
                from tautolib.truth import entailment_graph
                answer = entailment_graph(data["premises"], data["conclusion"], answer).serialize(format="turtle")
        elif args.command == "define":
            answer = define_concepts(_read_json(args.graph), args.terms or None)
            look = bool(answer["unknown"]) or any(c["status"] != "unique" for c in answer["concepts"].values())
        elif args.command == "roundtrip":
            answer = roundtrip_elements(_read_json(args.graph), args.terms)
            look = answer["verdict"] != "unique"
        else:
            data, edges, nodes = _load(args.graph, load)
            if args.command == "check":
                answer = check(edges, nodes)
                look = bool(answer)
            elif any(finding["kind"] == "shape" for finding in check(edges)):
                raise ValueError("the graph has malformed edges; run check")
            elif args.command == "reach":
                answer = reach(edges, args.terms)
                look = bool(answer["unknown"])
            elif args.command == "why":
                answer = [why(edges, node) for node in args.terms]
                look = any(not found["rows"] for found in answer)
            elif args.command == "cycles":
                from ontautology_shared._onto import graph_algorithms

                answer = graph_algorithms.relation_cycles([e for e in edges if not args.terms or e["kind"] in args.terms])
                look = bool(answer)
            elif args.command == "order":
                answer = order([e for e in edges if not args.terms or e["kind"] in args.terms], nodes=() if args.terms else nodes or ())
                look = answer["cycle"] is not None
            elif args.command == "ladder":
                answer = ladder(edges)
            else:
                from ontautology_shared._onto import ontology

                answer = ontology.key_report(data.get("items") or [], [tuple(term.split("+")) for term in args.terms])
                look = any(found["verdict"] != "key" for found in answer.values())
        text = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            args.output.write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)
    except (OSError, ValueError, KeyError, TypeError, ImportError) as error:
        print(f"ontautology: {error}", file=sys.stderr)
        return 1
    return 2 if look else 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    raise SystemExit(main())

