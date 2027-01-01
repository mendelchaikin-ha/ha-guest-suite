"""Shabbos and Yom Tov during a stay, worked out ahead by the Jewish Calendar integration."""

from __future__ import annotations

from contextvars import copy_context
from datetime import date, timedelta
import logging
from typing import Any

from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
ONE_DAY = timedelta(days=1)
MAX_DAYS = 60


def rest_days(hass: HomeAssistant, arrive: date, leave: date) -> list[dict[str, Any]]:
    """Return each Shabbos or Yom Tov of a stay with its candle lighting and end.

    The times follow the settings of the Jewish Calendar integration. Without it there are none.
    """
    entries = hass.config_entries.async_loaded_entries("jewish_calendar")
    if not entries:
        return []
    try:
        # The language is set for this calculation only, not for the other integration.
        return copy_context().run(
            _rest_days, entries[0].runtime_data.data, arrive, min(leave, arrive + MAX_DAYS * ONE_DAY)
        )
    except (ImportError, AttributeError, TypeError, ValueError) as err:
        _LOGGER.warning("Could not work out the Shabbos times of a stay: %s", err)
        return []


def _rest_days(settings: Any, arrive: date, leave: date) -> list[dict[str, Any]]:
    from hdate import HDateInfo, Zmanim
    from hdate.translator import set_language

    set_language("he")

    def info(day: date) -> HDateInfo:
        return HDateInfo(day, diaspora=settings.diaspora)

    def rests(day: date) -> bool:
        return info(day).is_shabbat or info(day).is_yom_tov

    def times(day: date) -> Zmanim:
        return Zmanim(
            date=day,
            location=settings.location,
            candle_lighting_offset=settings.candle_lighting_offset,
            havdalah_offset=settings.havdalah_offset,
        )

    found = []
    day = arrive
    while day <= leave:
        if not rests(day):
            day += ONE_DAY
            continue
        first = last = day
        while rests(first - ONE_DAY):
            first -= ONE_DAY
        while rests(last + ONE_DAY):
            last += ONE_DAY
        days = [first + n * ONE_DAY for n in range((last - first).days + 1)]
        names = []
        for one in map(info, days):
            # A Shabbos without a weekly portion falls in a Yom Tov, which already has a name.
            new = [str(h) for h in one.holidays] if one.is_yom_tov else []
            if one.is_shabbat and not one.is_yom_tov and one.parasha_obj.value:
                new = [f"פרשת {one.parasha}"]
            names += [name for name in new if name not in names]
        found.append(
            {
                "kind": "Yom Tov" if any(info(d).is_yom_tov for d in days) else "Shabbos",
                "last": "Shabbos" if info(last).is_shabbat else "Yom Tov",
                "name": " · ".join(names),
                "candles": [
                    lit.isoformat()
                    for d in days
                    if (lit := times(d - ONE_DAY).candle_lighting)
                ],
                "ends": end.isoformat() if (end := times(last).havdalah) else None,
            }
        )
        day = last + ONE_DAY
    return found
