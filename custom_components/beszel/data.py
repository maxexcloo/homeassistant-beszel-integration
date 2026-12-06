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

def system_defaults(entry=None):
    """Default per-system options, inheriting pre-subentry Hub-wide options."""
    options = entry.options if entry is not None else {}
    return {
        CONF_CONTAINERS: options.get(CONF_CONTAINERS, DEFAULT_CONTAINERS),
        CONF_NETWORK_PROBES: options.get(
            CONF_NETWORK_PROBES, DEFAULT_NETWORK_PROBES
        ),
        CONF_UPDATE_INTERVAL: options.get(
            CONF_UPDATE_INTERVAL, DEFAULT_UPDATE_INTERVAL
        ),
    }