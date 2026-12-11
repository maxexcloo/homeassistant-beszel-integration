"""Constants for the Beszel integration."""

from datetime import timedelta

from homeassistant.const import Platform

CONF_CONTAINERS = "containers"
CONF_NETWORK_PROBES = "network_probes"
CONF_SYSTEM_ID = "system_id"
CONF_UPDATE_INTERVAL = "update_interval"
DEFAULT_CONTAINERS = False
DEFAULT_NETWORK_PROBES = False
DEFAULT_UPDATE_INTERVAL = 1
DOMAIN = "beszel"
MANUFACTURER = "Beszel"
SUBENTRY_TYPE_SYSTEM = "system"
PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]
# Statistics records older than this no longer describe the system's current state.
STATS_MAX_AGE = timedelta(minutes=5)

# Beszel OS type codes mapped to display names and icons
OPERATING_SYSTEMS = {
    0: ("Linux", "mdi:linux"),
    1: ("Darwin (macOS)", "mdi:apple"),
    2: ("Windows", "mdi:microsoft-windows"),
    3: ("FreeBSD", "mdi:freebsd"),
}

# Beszel SystemInfo fields
ATTR_AGENT_VERSION = "v"
ATTR_CORES = "c"
ATTR_CPU_MODEL = "m"
ATTR_DASHBOARD_TEMPERATURE = "dt"
ATTR_KERNEL_VERSION = "k"
ATTR_OS = "os"
ATTR_PACKAGE_UPDATES = "pu"
ATTR_SERVICES = "sv"
ATTR_THREADS = "t"
ATTR_UPTIME = "u"

# Beszel SystemStats fields
ATTR_BANDWIDTH = "b"
ATTR_BATTERY = "bat"
ATTR_CPU_PERCENT = "cpu"
ATTR_DISK_IO = "dio"
ATTR_DISK_IO_STATS = "dios"
ATTR_DISK_PERCENT = "dp"
ATTR_DISK_READ_PS_MB = "dr"
ATTR_DISK_TOTAL_GB = "d"
ATTR_DISK_USED_GB = "du"
ATTR_DISK_WRITE_PS_MB = "dw"
ATTR_EXTRA_FS = "efs"
ATTR_GPU_DATA = "g"
ATTR_LOAD_AVERAGE = "la"
ATTR_MEM_BUFF_CACHE_GB = "mb"
ATTR_MEM_PERCENT = "mp"
ATTR_MEM_TOTAL_GB = "m"
ATTR_MEM_USED_GB = "mu"
ATTR_MEM_ZFS_ARC_GB = "mz"
ATTR_NET_RECV_PS_MB = "nr"
ATTR_NET_SENT_PS_MB = "ns"
ATTR_SWAP_PERCENT = "sp"
ATTR_SWAP_TOTAL_GB = "s"
ATTR_SWAP_USED_GB = "su"
ATTR_TEMPERATURES = "t"

# Beszel ExtraFsStats fields
ATTR_FS_DISK_IO_STATS = "dios"
ATTR_FS_DISK_PERCENT = "dp"
ATTR_FS_DISK_READ_BYTES = "rb"
ATTR_FS_DISK_READ_PS_MB = "r"
ATTR_FS_DISK_TOTAL_GB = "d"
ATTR_FS_DISK_USED_GB = "du"
ATTR_FS_DISK_WRITE_BYTES = "wb"
ATTR_FS_DISK_WRITE_PS_MB = "w"

# Beszel GPUData fields
ATTR_GPU_MEM_TOTAL_MB = "mt"
ATTR_GPU_MEM_USED_MB = "mu"
ATTR_GPU_NAME = "n"
ATTR_GPU_POWER_PACKAGE_W = "pp"
ATTR_GPU_POWER_W = "p"
ATTR_GPU_USAGE_PERCENT = "u"

# Beszel containers collection fields
ATTR_CONTAINER_CPU = "cpu"
ATTR_CONTAINER_HEALTH = "health"
ATTR_CONTAINER_IMAGE = "image"
ATTR_CONTAINER_MEMORY = "memory"
ATTR_CONTAINER_NAME = "name"
ATTR_CONTAINER_NET = "net"
ATTR_CONTAINER_UPDATED = "updated"

# Beszel RawMonitorStatsRecord fields
ATTR_PROBE_CREATED = "created"
ATTR_PROBE_RES_MAX = "res_max"
ATTR_PROBE_RES_MIN = "res_min"
ATTR_PROBE_RES_SUM = "res_sum"
ATTR_PROBE_SUCCESS_COUNT = "success_count"
ATTR_PROBE_TOTAL_COUNT = "total_count"

# Beszel smart_devices collection fields
ATTR_SMART_CYCLES = "cycles"
ATTR_SMART_HOURS = "hours"
ATTR_SMART_MODEL = "model"
ATTR_SMART_NAME = "name"
ATTR_SMART_SERIAL = "serial"
ATTR_SMART_STATE = "state"
ATTR_SMART_TEMPERATURE = "temp"
