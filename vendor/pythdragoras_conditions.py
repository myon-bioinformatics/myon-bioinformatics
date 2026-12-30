"""Dependency-free conditions over scalar, finite-set and ordered-sequence observations."""
from __future__ import annotations

import itertools, math, operator


EXACT_COVER_LIMIT = 18


class ConditionError(ValueError):
    """A condition or its observed value is invalid."""


COMPARISON_OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt,
                  ">=": operator.ge, "==": operator.eq, "!=": operator.ne}
SET_OPS = {"intersects": lambda actual, target: not actual.isdisjoint(target),
           "contains_all": set.issuperset,
           "covers_nonempty": lambda actual, target: bool(target) and not target.difference(actual),
           "disjoint": set.isdisjoint, "set_equals": operator.eq}


def _kind(value):
    if type(value) is bool:
        return "bool"
    if type(value) is str:
        return "string"
    if type(value) is int or (type(value) is float and math.isfinite(value)):
        return "number"
    raise ConditionError("condition values must be text, Boolean, or finite real numbers")


def _value_key(value):
    # Ordered composite IDs also round-trip through JSON arrays.
    if type(value) in (tuple, list):
        return ("sequence", tuple(_value_key(item) for item in value))
    # Keep Boolean IDs distinct from numeric IDs, just like scalar conditions.
    return (_kind(value), value)


def _finite_set(value):
    if type(value) not in (list, tuple, set, frozenset):
        raise ConditionError("set conditions require finite collections (list, tuple, set or frozenset)")
    return {_value_key(item) for item in value}


def _finite_sequence(value):
    if type(value) not in (list, tuple):
        raise ConditionError("sequence conditions require lists or tuples")
    return tuple(_value_key(item) for item in value)


def _numeric_range(value):
    if type(value) is not dict or set(value) != {"min", "max"}:
        raise ConditionError("range observations must be {min, max} objects")
    lo, hi = value["min"], value["max"]
    if lo is None and hi is None:
        raise ConditionError("range observations must specify at least one finite numeric bound")
    for bound in (lo, hi):
        if bound is not None and _kind(bound) != "number":
            raise ConditionError("range bounds must be finite real numbers or null")
    if lo is not None and hi is not None and lo > hi:
        raise ConditionError("range observation min must not exceed max")
    return lo, hi


def _compare_range(lo, hi, op, target):
    if op == "<":
        return True if hi is not None and hi < target else False if lo is not None and lo >= target else None
    if op == "<=":
        return True if hi is not None and hi <= target else False if lo is not None and lo > target else None
    if op == ">":
        return True if lo is not None and lo > target else False if hi is not None and hi <= target else None
    if op == ">=":
        return True if lo is not None and lo >= target else False if hi is not None and hi < target else None
    if op == "==":
        if lo is not None and hi is not None and lo == hi == target:
            return True
        if (lo is not None and lo > target) or (hi is not None and hi < target):
            return False
        return None
    if op == "!=":
        if (lo is not None and lo > target) or (hi is not None and hi < target):
            return True
        if lo is not None and hi is not None and lo == hi == target:
            return False
        return None
    raise ConditionError(f"unsupported range comparison operator: {op}")


def compare_condition(facts, condition):
    """Evaluate one declared {col, op, value} condition against facts.

    Return True or False for a known, comparable observation, None for an
    absent or null observation. Invalid conditions or values raise.
    Scalar comparisons retain exact numeric, string and Boolean semantics.
    Numeric conditions also accept closed or half-bounded range observations
    ``{"min": lo, "max": hi}`` (at least one finite numeric bound, ``min <= max``):
    return True iff every value in the interval satisfies the condition, False
    iff none does, and None when the interval straddles the threshold.
    Set comparisons ignore order and duplicates; members are scalar values or
    ordered composite IDs (nested lists/tuples). Booleans and numbers are
    distinct. 'intersects' requires a common member; 'contains_all' requires
    every target member in the observation, including a vacuous empty target.
    'covers_nonempty' is true iff the required set is nonempty and its
    complement relative to the observed set is empty. An empty required set
    is false even if observation is unknown; invalid observed values still
    raise. 'disjoint' requires no common member; 'set_equals' requires equal
    sets. 'sequence_equals' compares lists/tuples in order, retaining every
    occurrence and the same typed member semantics. Empty sequences are
    known; missing/null sequences remain unknown. An exact empty expectation
    can succeed for an observed empty sequence, not for an absent observation.
    The caller must establish evidence authenticity and scope.
    This evaluates a predicate, not acquisition or a scientific proof.
    """
    if not isinstance(facts, dict):
        raise ConditionError("facts must be an object")
    if (not isinstance(condition, dict) or set(condition) != {"col", "op", "value"}
            or not isinstance(condition["col"], str) or not condition["col"].strip()
            or not isinstance(condition["op"], str)
            or (condition["op"] not in COMPARISON_OPS and condition["op"] not in SET_OPS
                and condition["op"] != "sequence_equals")):
        raise ConditionError("condition must be {col, op, value} with a supported comparison")
    col, op, target = condition["col"], condition["op"], condition["value"]

    if op == "sequence_equals":
        required = _finite_sequence(target)
        actual = facts.get(col)
        return None if actual is None else _finite_sequence(actual) == required

    if op in SET_OPS:
        required = _finite_set(target)
        actual = facts.get(col)
        if actual is None:
            return False if op == 'covers_nonempty' and not required else None
        return SET_OPS[op](_finite_set(actual), required)

    expected = _kind(target)
    if expected == "bool" and op not in ("==", "!="):
        raise ConditionError("Boolean conditions allow only equality and inequality")
    actual = facts.get(col)
    if actual is None:
        return None
    if type(actual) is dict:
        if expected != "number":
            raise ConditionError("range observations require a numeric condition")
        lo, hi = _numeric_range(actual)
        return _compare_range(lo, hi, op, target)
    if _kind(actual) != expected:
        raise ConditionError("observed value and condition value have incompatible types")
    return COMPARISON_OPS[op](actual, target)


def compare_conditions(facts, conditions):
    """Evaluate nonempty named conditions against the same existing facts.

    Return a dict of independent True, False or None results in declaration
    order. Invalid IDs, conditions or facts raise; no partial result, aggregate
    verdict, evidence acquisition or mutation is performed.
    """
    if (not isinstance(conditions, dict) or not conditions
            or any(not isinstance(name, str) or not name.strip() for name in conditions)):
        raise ConditionError("conditions must be a nonempty object with nonblank string IDs")
    return {name: compare_condition(facts, condition) for name, condition in conditions.items()}


def _verdicts(verdicts):
    verdicts = list(verdicts)
    if any(verdict is not True and verdict is not False and verdict is not None for verdict in verdicts):
        raise ConditionError("verdicts must each be True, False or None")
    return verdicts


def conjunction(verdicts):
    """Combine existing True/False/None verdicts with the strong Kleene AND.

    One known False decides the result; otherwise one unknown keeps it unknown.
    An empty conjunction is True. Only exact True, False and None are accepted
    (0 and 1 are rejected), and nothing is evaluated, acquired or defaulted here:
    the caller asks for this combination explicitly.
    """
    verdicts = _verdicts(verdicts)
    return False if any(verdict is False for verdict in verdicts) else None if None in verdicts else True


def disjunction(verdicts):
    """Combine existing True/False/None verdicts with the strong Kleene OR.

    One known True decides the result; otherwise one unknown keeps it unknown.
    An empty disjunction is False. The same input rule as conjunction applies.
    """
    verdicts = _verdicts(verdicts)
    return True if any(verdict is True for verdict in verdicts) else None if None in verdicts else False


def _as_sets(universe, candidate_sets):
    if isinstance(universe, str) or not isinstance(universe, (list, tuple)):
        raise ValueError("universe must be a list")
    if not isinstance(candidate_sets, dict):
        raise ValueError("candidate_sets must be an object")
    seen, elements = set(), []
    for element in universe:
        if not isinstance(element, str):
            raise ValueError("universe elements must be strings")
        if element not in seen:
            seen.add(element)
            elements.append(element)
    sets = {}
    for name, members in candidate_sets.items():
        if not isinstance(name, str) or not name:
            raise ValueError("set names must be non-empty strings")
        if isinstance(members, str) or not isinstance(members, (list, tuple)):
            raise ValueError(f"{name} must list its elements")
        cleaned = []
        for member in members:
            if not isinstance(member, str):
                raise ValueError(f"{name} elements must be strings")
            cleaned.append(member)
        sets[name] = set(cleaned)
    return elements, sets


def _exact_cover(names, sets, target):
    # Only the attainable universe can ever be covered; irrelevant sets
    # cannot belong to a minimum-cardinality maximum cover.
    relevant = {name: sets[name] & target for name in names}
    names = [name for name in names if relevant[name]]
    target = set().union(*(relevant[name] for name in names))
    for size in range(len(names)):
        for combo in itertools.combinations(names, size):
            covered = set()
            for name in combo:
                covered |= relevant[name]
            if covered == target:
                return list(combo)
    return names


def _greedy_cover(names, sets, target):
    remaining = set(target)
    chosen = []
    while remaining:
        ranked = []
        for name in names:
            if name in chosen:
                continue
            gain = len(sets[name] & remaining)
            if gain:
                ranked.append((-gain, name))
        if not ranked:
            break
        ranked.sort()
        best = ranked[0][1]
        chosen.append(best)
        remaining -= sets[best]
    return chosen


def set_cover_min(universe, candidate_sets, *, limit=None):
    """Minimum set cover for a small instance, otherwise greedy.

    Names are sorted, then ``itertools.combinations`` walks them. A combination
    that covers the whole universe stops the search, so a full cover is a
    minimum-size set and ties take the first combination. When nothing covers
    the universe, the chosen set is the one that covers the most elements; an
    equal count keeps the earlier combination. The returned ``cover`` list is
    that choice, sorted. ``limit`` is the largest number of candidate sets
    solved exactly (default ``EXACT_COVER_LIMIT``). Each candidate also lists
    the universe elements that no other candidate contains.
    """
    if limit is None:
        limit = EXACT_COVER_LIMIT
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        raise ValueError("limit must be a non-negative integer")
    elements, sets = _as_sets(universe, candidate_sets)
    names = sorted(sets)
    target = set(elements)
    if len(names) > limit:
        chosen = _greedy_cover(names, sets, target)
        method = "greedy"
    else:
        chosen = _exact_cover(names, sets, target)
        method = "exact"
    covered = set()
    for name in chosen:
        covered |= sets[name] & target
    owners = {element: [] for element in elements}
    for name in names:
        for element in sets[name]:
            if element in owners:
                owners[element].append(name)
    unique = {name: [] for name in names}
    for element in elements:
        found = owners[element]
        if len(found) == 1:
            unique[found[0]].append(element)
    for name in unique:
        unique[name].sort()
    return {
        "complete": target <= covered,
        "cover": sorted(chosen),
        "method": method,
        "size": len(chosen),
        "uncovered": sorted(target - covered),
        "unique": unique,
    }
