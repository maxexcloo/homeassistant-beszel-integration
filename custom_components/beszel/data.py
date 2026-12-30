"""Shared helpers for interpreting Beszel data."""

from typing import Any


def as_number(value: Any) -> float | None:
    """Return a float, or None for a missing or malformed Beszel value."""
    try:
        return float(value)
    except TypeError, ValueError:
        return None


def probe_max_age(interval: Any) -> float:
    """Return how many seconds a probe sample stays fresh for its interval."""
    return max(300, (as_number(interval) or 0) + 120)
