"""Constants for Guest Suite."""

DOMAIN = "guest_suite"
VERSION = "1.1.0"

CONF_TITLE = "title"
CONF_CALENDAR = "calendar"
CONF_ENTITIES = "entities"
CONF_LABELS = "labels"
CONF_CHECK_IN_TIME = "check_in_time"
CONF_CHECK_OUT_TIME = "check_out_time"
CONF_MIN_TEMP = "min_temp"
CONF_MAX_TEMP = "max_temp"
CONF_WELCOME = "welcome"
CONF_INFO = "info"
CONF_LOGO = "logo"
CONF_STYLESHEET = "stylesheet"
CONF_ICON = "icon"
CONF_WEATHER = "weather"

# Alarms, covers (garage doors) and cameras are left out on purpose. A lock works only
# if the owner picks it, and only while the stay is on.
CONTROL_DOMAINS = [
    "climate",
    "fan",
    "input_boolean",
    "light",
    "lock",
    "media_player",
    "switch",
    "vacuum",
]
READ_DOMAINS = ["sensor", "binary_sensor"]
ALLOWED_DOMAINS = CONTROL_DOMAINS + READ_DOMAINS

KEEP_DAYS_AFTER_STAY = 30
MAX_COMMANDS_PER_MINUTE = 60
