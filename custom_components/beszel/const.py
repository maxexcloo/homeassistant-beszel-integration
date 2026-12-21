"""Constants for the Beszel integration."""

from datetime import timedelta

from homeassistant.const import Platform

CONF_CONTAINERS = "containers"
CONF_NETWORK_PROBES = "network_probes"
CONF_UPDATE_INTERVAL = "update_interval"
DEFAULT_CONTAINERS = False
DEFAULT_NETWORK_PROBES = False
DEFAULT_UPDATE_INTERVAL = 1
DOMAIN = "beszel"
MANUFACTURER = "Beszel"
PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]
# Statistics records older than this no longer describe the system's current state.
STATS_MAX_AGE = timedelta(minutes=5)

# Shared Beszel SystemInfo fields
ATTR_AGENT_VERSION = "v"
ATTR_CORES = "c"
ATTR_CPU_MODEL = "m"
ATTR_KERNEL_VERSION = "k"
ATTR_OS = "os"

# Shared Beszel smart_devices collection fields
ATTR_SMART_ATTRIBUTES = "attributes"
ATTR_SMART_CYCLES = "cycles"
ATTR_SMART_HOURS = "hours"
ATTR_SMART_MODEL = "model"
ATTR_SMART_NAME = "name"
ATTR_SMART_SERIAL = "serial"
ATTR_SMART_STATE = "state"
ATTR_SMART_TEMPERATURE = "temp"
