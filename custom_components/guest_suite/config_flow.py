"""Set up Guest Suite from the UI."""

from __future__ import annotations

import re
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

from .const import (
    ALLOWED_DOMAINS,
    CONF_CALENDAR,
    CONF_CHECK_IN_TIME,
    CONF_CHECK_OUT_TIME,
    CONF_ENTITIES,
    CONF_LABELS,
    CONF_ICON,
    CONF_INFO,
    CONF_LOGO,
    CONF_MAX_TEMP,
    CONF_MIN_TEMP,
    CONF_STYLESHEET,
    CONF_TITLE,
    CONF_WEATHER,
    CONF_WELCOME,
    DOMAIN,
)


def _schema(hass: HomeAssistant) -> vol.Schema:
    fahrenheit = hass.config.units.temperature_unit == "°F"
    low, high = (60, 80) if fahrenheit else (16, 27)
    temp = selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=40 if fahrenheit else 5,
            max=95 if fahrenheit else 35,
            mode=selector.NumberSelectorMode.BOX,
        )
    )
    multiline = selector.TextSelector(selector.TextSelectorConfig(multiline=True))
    return vol.Schema(
        {
            vol.Required(CONF_TITLE, default="Guest Suite"): selector.TextSelector(),
            vol.Required(CONF_CALENDAR): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="calendar")
            ),
            vol.Required(CONF_ENTITIES): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=ALLOWED_DOMAINS, multiple=True)
            ),
            vol.Optional(CONF_LABELS): multiline,
            vol.Required(
                CONF_CHECK_IN_TIME, default="00:00:00"
            ): selector.TimeSelector(),
            vol.Required(
                CONF_CHECK_OUT_TIME, default="23:59:00"
            ): selector.TimeSelector(),
            vol.Required(CONF_MIN_TEMP, default=low): temp,
            vol.Required(CONF_MAX_TEMP, default=high): temp,
            vol.Optional(CONF_WELCOME): multiline,
            vol.Optional(CONF_INFO): selector.TemplateSelector(),
            vol.Optional(CONF_WEATHER): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="weather")
            ),
            vol.Optional(CONF_LOGO): selector.TextSelector(),
            vol.Optional(CONF_ICON): selector.TextSelector(),
            vol.Optional(CONF_STYLESHEET): selector.TextSelector(),
        }
    )


def _errors(user_input: dict[str, Any]) -> dict[str, str]:
    """Allow only files from this Home Assistant's own www folder."""
    return {
        key: "not_local"
        for key in (CONF_LOGO, CONF_ICON, CONF_STYLESHEET)
        if user_input.get(key)
        and not re.fullmatch(r"/local/(?!.*\.\.)[\w./-]+(\?v=\w+)?", user_input[key])
    }


class GuestSuiteFlow(ConfigFlow, domain=DOMAIN):
    """Handle the setup form."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors = _errors(user_input or {})
        if user_input is not None and not errors:
            return self.async_create_entry(title=user_input[CONF_TITLE], data=user_input)
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                _schema(self.hass), user_input or {}
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> GuestSuiteOptions:
        return GuestSuiteOptions()


class GuestSuiteOptions(OptionsFlow):
    """Change the same settings later."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors = _errors(user_input or {})
        if user_input is not None and not errors:
            # A cleared box is missing from the input; store it as empty.
            return self.async_create_entry(
                data={
                    **dict.fromkeys(
                        (
                            CONF_LABELS,
                            CONF_WELCOME,
                            CONF_INFO,
                            CONF_WEATHER,
                            CONF_LOGO,
                            CONF_ICON,
                            CONF_STYLESHEET,
                        ),
                        "",
                    ),
                    **user_input,
                }
            )
        entry = self.config_entry
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                _schema(self.hass), {**entry.data, **entry.options, **(user_input or {})}
            ),
            errors=errors,
        )
