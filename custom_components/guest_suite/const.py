"""Constants for Guest Suite."""

DOMAIN = "guest_suite"
VERSION = "1.0.0"

CONF_TITLE = "title"
CONF_CALENDAR = "calendar"
CONF_ENTITIES = "entities"
CONF_LABELS = "labels"
CONF_CHECK_IN_TIME = "check_in_time"
CONF_CHECK_OUT_TIME = "check_out_time"
CONF_MIN_TEMP = "min_temp"
CONF_MAX_TEMP = "max_temp"
CONF_WELCOME = "welcome"

# Anything that could let someone in, or open the house, is left out on purpose.
CONTROL_DOMAINS = ["light", "switch", "fan", "climate", "input_boolean"]
READ_DOMAINS = ["sensor", "binary_sensor"]
ALLOWED_DOMAINS = CONTROL_DOMAINS + READ_DOMAINS

KEEP_DAYS_AFTER_STAY = 30
MAX_COMMANDS_PER_MINUTE = 60
