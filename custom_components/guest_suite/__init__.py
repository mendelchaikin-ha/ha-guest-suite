"""Guest Suite: book guests in and give them a link that ends with their stay."""

from __future__ import annotations

from pathlib import Path

import voluptuous as vol

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import CONF_WELCOME, DOMAIN, VERSION
from .http import async_register_views, lock_names
from .stays import StayManager

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

NAME = vol.All(cv.string, vol.Strip, vol.Length(min=1, max=100))
DETAILS = {
    vol.Optional("num_guests"): vol.All(vol.Coerce(int), vol.Range(min=1, max=30)),
    vol.Optional("phone"): cv.string,
    vol.Optional("notes"): cv.string,
    vol.Optional("message"): vol.All(cv.string, vol.Length(max=2000)),
    vol.Optional("lock_access"): cv.boolean,
    vol.Optional("check_in_time"): cv.time,
    vol.Optional("check_out_time"): cv.time,
}
REGISTER = vol.Schema(
    {
        vol.Required("guest_name"): NAME,
        vol.Required("check_in"): cv.date,
        vol.Required("check_out"): cv.date,
        **DETAILS,
    }
)
UPDATE = vol.Schema(
    {
        vol.Required("stay_id"): cv.string,
        vol.Optional("guest_name"): NAME,
        vol.Optional("check_in"): cv.date,
        vol.Optional("check_out"): cv.date,
        **DETAILS,
    }
)
HOUSE_NOTES = vol.Schema(
    {vol.Required("text"): vol.All(cv.string, vol.Length(max=4000))}
)
CANCEL = vol.Schema({vol.Required("stay_id"): cv.string})


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the page, the card and the actions."""

    def manager() -> StayManager:
        if DOMAIN not in hass.data:
            raise ServiceValidationError("Guest Suite is not set up")
        return hass.data[DOMAIN]

    async def register(call: ServiceCall) -> ServiceResponse:
        return await manager().async_register(dict(call.data))

    async def update(call: ServiceCall) -> ServiceResponse:
        data = dict(call.data)
        return await manager().async_update(data.pop("stay_id"), data)

    async def cancel(call: ServiceCall) -> ServiceResponse:
        return await manager().async_cancel(call.data["stay_id"])

    async def list_stays(call: ServiceCall) -> ServiceResponse:
        return {
            "stays": manager().list(),
            "house_notes": manager().options.get(CONF_WELCOME, ""),
            "locks": lock_names(manager()),
        }

    async def house_notes(call: ServiceCall) -> None:
        manager().set_house_notes(call.data["text"])

    add = hass.services.async_register
    add(DOMAIN, "register", register, REGISTER, SupportsResponse.OPTIONAL)
    add(DOMAIN, "update", update, UPDATE, SupportsResponse.OPTIONAL)
    add(DOMAIN, "cancel", cancel, CANCEL, SupportsResponse.OPTIONAL)
    add(DOMAIN, "list", list_stays, vol.Schema({}), SupportsResponse.ONLY)

    add(DOMAIN, "house_notes", house_notes, HOUSE_NOTES)

    await async_register_views(hass)
    card = "/guest_suite_static/guest-suite-card.js"
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                card,
                str(Path(__file__).parent / "static" / "guest-suite-card.js"),
                True,
            )
        ]
    )
    add_extra_js_url(hass, f"{card}?v={VERSION}")
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    manager = StayManager(hass, entry)
    await manager.async_load()
    hass.data[DOMAIN] = manager
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Turn every link off while the integration is not loaded."""
    hass.data.pop(DOMAIN, None)
    return True
