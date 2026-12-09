"""Shared helpers for interpreting Beszel data."""

from .const import (
    CONF_CONTAINERS,
    CONF_NETWORK_PROBES,
    CONF_UPDATE_INTERVAL,
    DEFAULT_CONTAINERS,
    DEFAULT_NETWORK_PROBES,
    DEFAULT_UPDATE_INTERVAL,
)


def as_number(value):
    """Return a float, or None for a missing or malformed Beszel value."""
    try:
        return float(value)
    except TypeError, ValueError:
        return None


def probe_max_age(interval):
    """Return how many seconds a probe sample stays fresh for its interval."""
    return max(300, (as_number(interval) or 0) + 120)


def system_defaults():
    """Return the default per-system options."""
    return {
        CONF_CONTAINERS: DEFAULT_CONTAINERS,
        CONF_NETWORK_PROBES: DEFAULT_NETWORK_PROBES,
        CONF_UPDATE_INTERVAL: DEFAULT_UPDATE_INTERVAL,
    }
