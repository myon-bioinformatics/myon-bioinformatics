"""Dependency-free conditions over scalar, finite-set and ordered-sequence observations."""
from __future__ import annotations

import math
import operator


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


def compare_condition(facts, condition):
    """Evaluate one declared {col, op, value} condition against facts.

    Return True or False for a known, comparable observation, None for an
    absent or null observation. Invalid conditions or values raise.
    Scalar comparisons retain exact numeric, string and Boolean semantics.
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
