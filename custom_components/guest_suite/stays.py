"""Guest stays: storage, calendar bookings and the links that go with them."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
import logging
import secrets
from typing import Any

from homeassistant.components.calendar.const import DATA_COMPONENT
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CALENDAR,
    CONF_CHECK_IN_TIME,
    CONF_CHECK_OUT_TIME,
    CONF_WELCOME,
    DOMAIN,
    KEEP_DAYS_AFTER_STAY,
)

_LOGGER = logging.getLogger(__name__)


def _day(value: date | datetime) -> date:
    """Return the local calendar day of an event boundary."""
    return dt_util.as_local(value).date() if isinstance(value, datetime) else value


class StayManager:
    """Keep the list of stays."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._store: Store[dict[str, Any]] = Store(hass, 1, DOMAIN, private=True)
        self.stays: dict[str, dict[str, Any]] = {}

    @property
    def options(self) -> dict[str, Any]:
        return {**self.entry.data, **self.entry.options}

    async def async_load(self) -> None:
        data = await self._store.async_load()
        self.stays = (data or {}).get("stays", {})
        cutoff = dt_util.now() - timedelta(days=KEEP_DAYS_AFTER_STAY)
        old = [k for k, s in self.stays.items() if self.window(s)[1] < cutoff]
        for stay_id in old:
            del self.stays[stay_id]
        if old:
            await self._save()

    async def _save(self) -> None:
        await self._store.async_save({"stays": self.stays})

    # ---- reading -----------------------------------------------------------

    def window(self, stay: dict[str, Any]) -> tuple[datetime, datetime]:
        """Return when the link starts and stops working."""
        tz = dt_util.get_default_time_zone()
        return tuple(
            datetime.combine(
                date.fromisoformat(stay[day]), time.fromisoformat(stay[at]), tzinfo=tz
            )
            for day, at in (
                ("check_in", "check_in_time"),
                ("check_out", "check_out_time"),
            )
        )

    def status(self, stay: dict[str, Any]) -> str:
        start, end = self.window(stay)
        now = dt_util.now()
        if now < start:
            return "upcoming"
        return "active" if now < end else "ended"

    @staticmethod
    def may_unlock(stay: dict[str, Any]) -> bool:
        """Say if this stay includes the locks. Stays made before the choice existed do."""
        return stay.get("lock_access", True)

    def by_token(self, token: str) -> dict[str, Any] | None:
        for stay in self.stays.values():
            if secrets.compare_digest(stay["token"].encode(), token.encode()):
                return stay
        return None

    def link(self, stay: dict[str, Any]) -> str:
        path = f"/guest-suite/{stay['token']}"
        try:
            return get_url(self.hass, allow_internal=False, prefer_external=True) + path
        except NoURLAvailableError as err:
            raise HomeAssistantError(
                "Set an external address under Settings > System > Network first, "
                "so that guests can open the link"
            ) from err

    def describe(self, stay: dict[str, Any]) -> dict[str, Any]:
        start, end = self.window(stay)
        return {
            "message": "",
            "lock_access": self.may_unlock(stay),
            **{k: v for k, v in stay.items() if k != "token"},
            "status": self.status(stay),
            "link": self.link(stay),
            "starts": start.isoformat(),
            "expires": end.isoformat(),
        }

    def list(self) -> list[dict[str, Any]]:
        """Return current and coming stays, soonest first."""
        stays = [s for s in self.stays.values() if self.status(s) != "ended"]
        return [self.describe(s) for s in sorted(stays, key=lambda s: s["check_in"])]

    # ---- calendar ----------------------------------------------------------

    def _calendar(self):
        entity_id = self.options[CONF_CALENDAR]
        component = self.hass.data.get(DATA_COMPONENT)
        entity = component.get_entity(entity_id) if component else None
        if entity is None or not entity.available:
            raise HomeAssistantError(f"The calendar {entity_id} is not available")
        return entity

    async def _events(self, check_in: date, check_out: date) -> list:
        tz = dt_util.get_default_time_zone()
        return await self._calendar().async_get_events(
            self.hass,
            datetime.combine(check_in, time.min, tzinfo=tz),
            datetime.combine(check_out, time.min, tzinfo=tz),
        )

    async def _check_free(
        self, check_in: date, check_out: date, ignore: str | None = None
    ) -> None:
        clashes = [
            f"{e.summary} ({_day(e.start):%b %-d} to {_day(e.end):%b %-d})"
            for e in await self._events(check_in, check_out)
            if _day(e.end) > check_in
            and _day(e.start) < check_out
            and not (ignore and f"Stay ID: {ignore}" in (e.description or ""))
        ]
        if clashes:
            raise ServiceValidationError(
                f"The suite is already booked then: {'; '.join(clashes)}"
            )

    async def _add_event(self, stay: dict[str, Any]) -> None:
        count = stay["num_guests"]
        await self.hass.services.async_call(
            "calendar",
            "create_event",
            {
                "summary": f"{stay['guest_name']} "
                f"({count} guest{'' if count == 1 else 's'})",
                "description": (
                    f"Guests: {stay['guest_name']}\n"
                    f"Number of guests: {count}\n"
                    f"Phone: {stay['phone']}\n"
                    f"Notes: {stay['notes']}\n"
                    f"Stay ID: {stay['id']}"
                ),
                "start_date": stay["check_in"],
                "end_date": stay["check_out"],
            },
            blocking=True,
            target={"entity_id": self.options[CONF_CALENDAR]},
        )

    async def _remove_event(self, stay: dict[str, Any]) -> bool:
        calendar = self._calendar()
        for event in await self._events(
            date.fromisoformat(stay["check_in"]), date.fromisoformat(stay["check_out"])
        ):
            if event.uid and f"Stay ID: {stay['id']}" in (event.description or ""):
                await calendar.async_delete_event(event.uid)
                calendar.async_write_ha_state()
                return True
        return False

    # ---- changing ----------------------------------------------------------

    def _build(self, data: dict[str, Any], stay: dict[str, Any]) -> dict[str, Any]:
        """Merge new values into a stay and check the dates make sense."""
        new = {**stay}
        for key in ("guest_name", "num_guests", "phone", "notes", "message", "lock_access"):
            if key in data:
                new[key] = data[key]
        for key in ("check_in", "check_out"):
            if key in data:
                new[key] = data[key].isoformat()
        for key in ("check_in_time", "check_out_time"):
            if key in data:
                new[key] = data[key].strftime("%H:%M")
        if new["check_out"] <= new["check_in"]:
            raise ServiceValidationError("Check-out must be after check-in")
        if self.window(new)[1] <= dt_util.now():
            raise ServiceValidationError("That stay is already over")
        return new

    async def async_register(self, data: dict[str, Any]) -> dict[str, Any]:
        stay = self._build(
            data,
            {
                "id": secrets.token_hex(4),
                "token": secrets.token_urlsafe(24),
                "guest_name": "",
                "num_guests": 1,
                "phone": "",
                "notes": "",
                "message": "",
                "lock_access": False,
                "check_in_time": self.options[CONF_CHECK_IN_TIME][:5],
                "check_out_time": self.options[CONF_CHECK_OUT_TIME][:5],
            },
        )
        self.link(stay)  # fail before booking if no link can be made
        await self._check_free(data["check_in"], data["check_out"])
        await self._add_event(stay)
        self.stays[stay["id"]] = stay
        await self._save()
        return self.describe(stay)

    def _get(self, stay_id: str) -> dict[str, Any]:
        if stay_id not in self.stays:
            raise ServiceValidationError("That stay no longer exists")
        return self.stays[stay_id]

    async def async_update(self, stay_id: str, data: dict[str, Any]) -> dict[str, Any]:
        old = self._get(stay_id)
        new = self._build(data, old)
        if set(data) <= {"message", "lock_access"}:  # nothing on the calendar changes
            self.stays[stay_id] = new
            await self._save()
            return self.describe(new)
        await self._check_free(
            date.fromisoformat(new["check_in"]),
            date.fromisoformat(new["check_out"]),
            ignore=stay_id,
        )
        await self._remove_event(old)
        try:
            await self._add_event(new)
        except Exception:
            await self._add_event(old)
            raise
        self.stays[stay_id] = new
        await self._save()
        return self.describe(new)

    def set_house_notes(self, text: str) -> None:
        """Store the note that every guest sees."""
        self.hass.config_entries.async_update_entry(
            self.entry, options={**self.options, CONF_WELCOME: text}
        )

    async def async_cancel(self, stay_id: str) -> dict[str, Any]:
        """Stop the link at once, then take the booking off the calendar."""
        stay = self._get(stay_id)
        del self.stays[stay_id]
        await self._save()
        try:
            removed = await self._remove_event(stay)
        except Exception:  # noqa: BLE001 - the link is off; report the rest
            _LOGGER.exception("Could not remove the booking from the calendar")
            removed = False
        return {"cancelled": True, "calendar_event_removed": removed}
