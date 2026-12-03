"""Dependency-free conditions over scalar observations."""
from __future__ import annotations

import math
import operator


class ConditionError(ValueError):
    """A condition or its observed value is invalid."""


COMPARISON_OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt,
                  ">=": operator.ge, "==": operator.eq, "!=": operator.ne}


def compare_condition(facts, condition):
    """Evaluate one declared {col, op, value} condition against scalar facts.

    Return True or False for a known, comparable observation, None for an
    absent or null observation. Invalid condition definitions or incompatible
    observed values raise instead of turning bad input into a false result.
    Numbers are compared without conversion/rounding; bool is not a number.
    Strings use Python's exact ordering, and booleans allow equality only.
    This evaluates a predicate, not a logical formula or a scientific proof.
    """
    if not isinstance(facts, dict):
        raise ConditionError("facts must be an object")
    if (not isinstance(condition, dict) or set(condition) != {"col", "op", "value"}
            or not isinstance(condition["col"], str) or not condition["col"].strip()
            or not isinstance(condition["op"], str) or condition["op"] not in COMPARISON_OPS):
        raise ConditionError("condition must be {col, op, value} with a supported comparison")
    col, op, target = condition["col"], condition["op"], condition["value"]

    def kind(value):
        if type(value) is bool:
            return "bool"
        if type(value) is str:
            return "string"
        if type(value) is int or (type(value) is float and math.isfinite(value)):
            return "number"
        raise ConditionError("condition values must be text, Boolean, or finite real numbers")

    expected = kind(target)
    if expected == "bool" and op not in ("==", "!="):
        raise ConditionError("Boolean conditions allow only equality and inequality")
    actual = facts.get(col)
    if actual is None:
        return None
    if kind(actual) != expected:
        raise ConditionError("observed value and condition value have incompatible types")
    return COMPARISON_OPS[op](actual, target)

