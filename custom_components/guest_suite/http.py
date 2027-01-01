"""The page guests open from their link.

A link carries a long random token. Every request checks that the token belongs to a
stay that is on right now, and only ever touches the entities chosen in the options.
Guests never get a Home Assistant login or token.
"""

from __future__ import annotations

import base64
from collections import deque
import hashlib
from html import escape
from io import BytesIO
import logging
from http import HTTPStatus
import json
import math
import re
from pathlib import Path
import secrets
import time
from typing import Any

from aiohttp import web
from PIL import Image

from homeassistant.components.http import HomeAssistantView
from homeassistant.components.media_player import MediaPlayerEntityFeature as Media
from homeassistant.components.vacuum import VacuumEntityFeature as Vacuum
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError, TemplateError
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .const import (
    ALLOWED_DOMAINS,
    CONF_ENTITIES,
    CONF_ICON,
    CONF_INFO,
    CONF_LABELS,
    CONF_LOGO,
    CONF_MAX_TEMP,
    CONF_MIN_TEMP,
    CONF_STYLESHEET,
    CONF_TITLE,
    CONF_WEATHER,
    CONF_WELCOME,
    CONTROL_DOMAINS,
    DOMAIN,
    MAX_COMMANDS_PER_MINUTE,
)
from .jewish import rest_days
from .stays import StayManager

_LOGGER = logging.getLogger(__name__)

SWITCHED = ("light", "switch", "fan", "input_boolean")
HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow",
    "X-Content-Type-Options": "nosniff",
}


# command: (feature the device needs, service)
MEDIA_COMMANDS = {
    "play": (Media.PLAY, "media_play"),
    "pause": (Media.PAUSE, "media_pause"),
    "next": (Media.NEXT_TRACK, "media_next_track"),
    "previous": (Media.PREVIOUS_TRACK, "media_previous_track"),
}
VACUUM_COMMANDS = {
    "start": (Vacuum.START, "start"),
    "pause": (Vacuum.PAUSE, "pause"),
    "dock": (Vacuum.RETURN_HOME, "return_to_base"),
}


class BadCommand(Exception):
    """The guest asked for something that is not offered."""


def entity_key(entity_id: str) -> str:
    """Return a stable public name for an entity, without giving away its ID."""
    return hashlib.sha256(entity_id.encode()).hexdigest()[:12]


def allowed_entities(manager: StayManager, stay: dict) -> dict[str, str]:
    """Return what this guest may see and use."""
    locks = manager.may_unlock(stay)
    return {
        entity_key(e): e
        for e in manager.options.get(CONF_ENTITIES, [])
        if e.split(".")[0] in ALLOWED_DOMAINS and (locks or not e.startswith("lock."))
    }


def parse_labels(text: str) -> dict[str, str]:
    """Parse lines like `light.lamp: Bedside lamp` or `light.lamp: Bedroom / Lamp`."""
    labels = {}
    for line in (text or "").splitlines():
        entity_id, sep, label = line.partition(":")
        if sep and label.strip():
            labels[entity_id.strip()] = label.strip()
    return labels


def lock_names(manager: StayManager) -> list[str]:
    """Return the names of the locks a stay can include."""
    labels = parse_labels(manager.options.get(CONF_LABELS, ""))
    states = manager.hass.states
    return [
        labels.get(e) or (states.get(e).name if states.get(e) else "Door")
        for e in manager.options.get(CONF_ENTITIES, [])
        if e.startswith("lock.")
    ]


def render_info(manager: StayManager) -> dict[str, Any]:
    """Render the owner's info template.

    `Label | value` makes a labelled line, `# Heading` starts a list, and `@name` names
    a look for the owner's style sheet.
    """
    out: dict[str, Any] = {"look": "", "lines": []}
    source = manager.options.get(CONF_INFO)
    if not source:
        return out
    try:
        text = Template(source, manager.hass).async_render(parse_result=False)
    except TemplateError as err:
        _LOGGER.warning("The info template for the guest page failed: %s", err)
        return out
    for line in map(str.strip, str(text).splitlines()):
        if re.fullmatch(r"@[a-z]+", line):
            out["look"] = line[1:]
        elif line.startswith("# "):
            out["lines"].append({"heading": line[2:].strip()})
        else:
            label, sep, value = line.partition("|")
            if not sep:
                label, value = "", line
            if value.strip():
                out["lines"].append({"label": label.strip(), "value": value.strip()})
    return out


FORECAST_SECONDS = 1800


async def read_weather(
    manager: StayManager, cache: dict[str, Any], stay: tuple[str, str] | None = None
) -> dict | None:
    """Return the weather now and the days ahead. Forecasts are kept for half an hour.

    With the first and last day of a stay, the days ahead are the days of that stay.
    """
    entity_id = manager.options.get(CONF_WEATHER)
    state = manager.hass.states.get(entity_id) if entity_id else None
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    if cache.get("for") != entity_id or cache["until"] < time.monotonic():
        days = []
        try:
            reply = await manager.hass.services.async_call(
                "weather",
                "get_forecasts",
                {"entity_id": entity_id, "type": "daily"},
                blocking=True,
                return_response=True,
            )
            for day in reply[entity_id]["forecast"][:16]:
                when = dt_util.parse_datetime(day["datetime"])
                days.append(
                    {
                        "date": dt_util.as_local(when).date().isoformat(),
                        "state": day.get("condition"),
                        "high": day.get("temperature"),
                        "low": day.get("templow"),
                    }
                )
        except (HomeAssistantError, vol.Invalid, KeyError, TypeError, AttributeError):
            _LOGGER.debug("No daily forecast from %s", entity_id)
        # Later in the day a forecast covers only what is left of it, so keep the extremes.
        for old in cache.get("days", []):
            for day in days:
                if day["date"] == old["date"]:
                    for key, pick in (("high", max), ("low", min)):
                        both = [v for v in (day[key], old[key]) if v is not None]
                        day[key] = pick(both) if both else None
        cache.update(
            {"for": entity_id, "days": days, "until": time.monotonic() + FORECAST_SECONDS}
        )
    today = dt_util.now().date().isoformat()
    attrs = state.attributes
    return {
        "state": state.state,
        **{
            key: attrs.get(key)
            for key in ("temperature", "humidity", "wind_speed", "wind_speed_unit", "uv_index")
        },
        "days": [d for d in cache["days"] if stay[0] <= d["date"] <= stay[1]]
        if stay
        else [d for d in cache["days"] if d["date"] >= today][:4],
    }


ICON_SIZES = (192, 512)


def short_name(title: str) -> str:
    """Return the title without "The", as phones cut off long names under an icon."""
    return re.sub(r"^the\s+(?=\S)", "", title.strip(), flags=re.IGNORECASE)


def sized_icon(config_path: Path, setting: str, size: int) -> bytes:
    with Image.open(BytesIO(read_icon(config_path, setting))) as picture:
        out = BytesIO()
        picture.convert("RGB").resize((size, size), Image.Resampling.LANCZOS).save(out, "PNG")
    return out.getvalue()


def read_icon(config_path: Path, setting: str) -> bytes:
    """Return the home screen icon: the owner's, or the plain one."""
    if setting:
        path = config_path / "www" / setting.removeprefix("/local/").partition("?")[0]
        try:
            data = path.read_bytes()
            if path.suffix == ".txt":
                data = base64.b64decode(data)
            if data.startswith(b"\x89PNG"):
                return data
            _LOGGER.warning("%s is not a PNG picture", setting)
        except (OSError, ValueError) as err:
            _LOGGER.warning("Could not read the app icon %s: %s", setting, err)
    return (Path(__file__).parent / "static" / "icon.png").read_bytes()


def _temp_range(manager: StayManager, state: State) -> tuple[float, float]:
    low = max(manager.options[CONF_MIN_TEMP], state.attributes.get("min_temp", 0))
    high = min(manager.options[CONF_MAX_TEMP], state.attributes.get("max_temp", 999))
    return low, high


def _features(state: State) -> int:
    return int(state.attributes.get("supported_features") or 0)


def _offered(state: State, commands: dict) -> list[str]:
    return [c for c, (need, _) in commands.items() if _features(state) & need]


def describe_entity(manager: StayManager, entity_id: str, label: str | None) -> dict:
    state = manager.hass.states.get(entity_id)
    domain = entity_id.split(".")[0]
    room, _, name = (label or "").rpartition(" / ")
    out: dict[str, Any] = {
        "key": entity_key(entity_id),
        "type": "switch" if domain in ("switch", "fan", "input_boolean") else domain,
        "room": room,
        "name": name or (state.name.strip() if state else "Device"),
        "available": state is not None
        and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN),
    }
    if not out["available"]:
        return out
    attrs = state.attributes
    out["state"] = state.state
    if domain == "light":
        modes = attrs.get("supported_color_modes") or []
        out["dimmable"] = any(m != "onoff" for m in modes)
        out["brightness"] = round((attrs.get("brightness") or 0) / 2.55)
    elif domain == "climate":
        low, high = _temp_range(manager, state)
        out.update(
            modes=attrs.get("hvac_modes", []),
            current=attrs.get("current_temperature"),
            target=attrs.get("temperature"),
            min=low,
            max=high,
            step=attrs.get("target_temp_step") or 1,
            fan=attrs.get("fan_mode"),
            fans=attrs.get("fan_modes") or [],
        )
    elif domain == "media_player":
        out["commands"] = _offered(state, MEDIA_COMMANDS)
        out["playing"] = " by ".join(
            str(attrs[k]) for k in ("media_title", "media_artist") if attrs.get(k)
        )
        if _features(state) & Media.VOLUME_SET and attrs.get("volume_level") is not None:
            out["volume"] = round(attrs["volume_level"] * 100)
    elif domain == "vacuum":
        out["commands"] = _offered(state, VACUUM_COMMANDS)
    elif domain in ("sensor", "binary_sensor"):
        out["unit"] = attrs.get("unit_of_measurement", "")
    return out


def build_call(
    manager: StayManager, entity_id: str, command: Any, value: Any
) -> tuple[str, str, dict[str, Any]]:
    """Turn a guest's command into the one service call it may make."""
    domain = entity_id.split(".")[0]
    state = manager.hass.states.get(entity_id)
    if domain not in CONTROL_DOMAINS or state is None:
        raise BadCommand
    if domain in SWITCHED and command in ("on", "off"):
        return domain, f"turn_{command}", {}
    if domain == "lock" and command in ("lock", "unlock"):
        return domain, command, {}
    for kind, commands in (
        ("media_player", MEDIA_COMMANDS),
        ("vacuum", VACUUM_COMMANDS),
    ):
        if domain == kind and command in _offered(state, commands):
            return domain, commands[command][1], {}
    number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if number and not math.isfinite(value):
        raise BadCommand
    if domain == "light" and command == "brightness" and number:
        return domain, "turn_on", {"brightness_pct": max(1, min(100, round(value)))}
    if (
        domain == "media_player"
        and command == "volume"
        and number
        and _features(state) & Media.VOLUME_SET
    ):
        level = max(0, min(100, value)) / 100
        return domain, "volume_set", {"volume_level": level}
    if domain == "climate":
        if command == "mode" and value in state.attributes.get("hvac_modes", []):
            return domain, "set_hvac_mode", {"hvac_mode": value}
        if command == "fan" and value in (state.attributes.get("fan_modes") or []):
            return domain, "set_fan_mode", {"fan_mode": value}
        if command == "temperature" and number:
            low, high = _temp_range(manager, state)
            return (
                domain,
                "set_temperature",
                {"temperature": max(low, min(high, value))},
            )
    raise BadCommand


class _GuestView(HomeAssistantView):
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    def _find(self, token: str) -> tuple[StayManager | None, dict | None]:
        manager: StayManager | None = self.hass.data.get(DOMAIN)
        return manager, manager.by_token(token) if manager else None

    def _json(self, data: Any, status: int = HTTPStatus.OK) -> web.Response:
        return self.json(data, status_code=status, headers=HEADERS)


PAGE = Path(__file__).parent / "static" / "guest.html"


class GuestPageView(_GuestView):
    """Serve the page. It holds no data: the page asks for that itself."""

    url = "/guest-suite/{token}"
    name = "guest_suite:page"

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(hass)
        self._html = ""
        self._read_at = 0

    def _read(self) -> str:
        """Read the page again when an update changed it, so that needs no restart."""
        changed = PAGE.stat().st_mtime_ns
        if changed != self._read_at:
            self._html, self._read_at = PAGE.read_text("utf-8"), changed
        return self._html

    def _app_tags(self, manager: StayManager, stay: dict) -> str:
        """Let phones add the page to the home screen, and name it when it is shared."""
        path = f"/guest-suite/{stay['token']}"
        title = manager.options[CONF_TITLE]
        try:
            picture = f'<meta property="og:image" content="{escape(manager.link(stay))}/icon.png">'
        except HomeAssistantError:
            picture = ""
        return (
            f'<link rel="manifest" href="{path}/manifest.json">'
            f'<link rel="apple-touch-icon" href="{path}/icon.png">'
            f'<meta name="apple-mobile-web-app-title" content="{escape(short_name(title))}">'
            f'<meta property="og:title" content="{escape(title)}">'
            + picture
        )

    async def get(self, request: web.Request, token: str) -> web.Response:
        nonce = secrets.token_urlsafe(12)
        # Only real links get the family's look, so strangers learn no name here.
        manager, stay = self._find(token)
        options = manager.options if stay else {}
        logo, sheet = options.get(CONF_LOGO), options.get(CONF_STYLESHEET)
        html = await self.hass.async_add_executor_job(self._read)
        html = html.replace("__NONCE__", nonce).replace("__EMBED__", "yes")
        html = html.replace(
            "<!--APP-->", self._app_tags(manager, stay) if stay else ""
        ).replace(
            "<!--STYLESHEET-->",
            f'<link rel="stylesheet" href="{escape(sheet)}">' if sheet else "",
        ).replace(
            "<!--LOGO-->",
            f'<img id="logo" src="{escape(logo)}" alt="{escape(options[CONF_TITLE])}">'
            if logo
            else '<h1 id="title"></h1>',
        )
        return web.Response(
            text=html,
            content_type="text/html",
            headers={
                **HEADERS,
                # A guest may show their page as a dashboard in their own Home Assistant, whose
                # address is not known here. Only someone who has the secret link can frame it.
                "Content-Security-Policy": (
                    f"default-src 'none'; script-src 'nonce-{nonce}'; "
                    f"style-src 'nonce-{nonce}' 'self' https://fonts.googleapis.com; "
                    "font-src 'self' https://fonts.gstatic.com; "
                    "connect-src 'self'; manifest-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; "
                    "frame-ancestors *"
                ),
            },
        )


class GuestManifestView(_GuestView):
    """Describe the page as an app that opens this guest's own link."""

    url = "/guest-suite/{token}/manifest.json"
    name = "guest_suite:manifest"

    async def get(self, request: web.Request, token: str) -> web.Response:
        manager, stay = self._find(token)
        if stay is None:
            return self._json({"error": "ended"}, HTTPStatus.NOT_FOUND)
        path = f"/guest-suite/{stay['token']}"
        title = manager.options[CONF_TITLE]
        return self._json(
            {
                "id": path,
                "name": title,
                "short_name": short_name(title),
                "start_url": path,
                "scope": path,
                "display": "standalone",
                "background_color": "#141011",
                "theme_color": "#141011",
                "icons": [
                    {
                        "src": f"{path}/icon.png?size={size}",
                        "sizes": f"{size}x{size}",
                        "type": "image/png",
                        "purpose": purpose,
                    }
                    for size in ICON_SIZES
                    for purpose in ("any", "maskable")
                ],
            }
        )


class GuestIconView(_GuestView):
    """Serve the home screen icon."""

    url = "/guest-suite/{token}/icon.png"
    name = "guest_suite:icon"

    async def get(self, request: web.Request, token: str) -> web.Response:
        manager, stay = self._find(token)
        if stay is None:
            return self._json({"error": "ended"}, HTTPStatus.NOT_FOUND)
        data = await self.hass.async_add_executor_job(
            sized_icon,
            Path(self.hass.config.config_dir),
            manager.options.get(CONF_ICON) or "",
            512 if request.query.get("size") == "512" else 192,
        )
        return web.Response(body=data, content_type="image/png", headers=HEADERS)


class GuestStateView(_GuestView):
    """Tell the page who it is for and how the suite is set."""

    url = "/guest-suite/{token}/state"
    name = "guest_suite:state"

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(hass)
        self._forecast: dict[str, Any] = {}

    async def get(self, request: web.Request, token: str) -> web.Response:
        manager, stay = self._find(token)
        if stay is None:
            return self._json({"status": "ended"})
        status = manager.status(stay)
        title = manager.options[CONF_TITLE]
        if status == "ended":
            return self._json({"status": status, "title": title})
        start, end = manager.window(stay)
        info = render_info(manager)
        data = {
            "look": info["look"],
            "status": status,
            "title": title,
            "guest": stay["guest_name"],
            "starts": start.isoformat(),
            "expires": end.isoformat(),
            "time_zone": self.hass.config.time_zone,
        }
        if status == "upcoming":
            # Dates, Shabbos and the forecast only: nothing about the home itself yet.
            lines = info["lines"]
            data["info"] = [line for line in lines if line.get("label") == ""]
            data["rest"] = rest_days(self.hass, start.date(), end.date())
            dates = (stay["check_in"], stay["check_out"])
            data["weather"] = await read_weather(manager, self._forecast, dates)
            data["unit"] = self.hass.config.units.temperature_unit
        if status == "active":
            labels = parse_labels(manager.options.get(CONF_LABELS, ""))
            data["welcome"] = manager.options.get(CONF_WELCOME, "")
            data["message"] = stay.get("message", "")
            data["info"] = info["lines"]
            data["weather"] = await read_weather(manager, self._forecast)
            data["unit"] = self.hass.config.units.temperature_unit
            data["entities"] = [
                describe_entity(manager, e, labels.get(e))
                for e in allowed_entities(manager, stay).values()
                # One that is gone for now comes back by itself when it returns.
                if self.hass.states.get(e)
            ]
        return self._json(data)


class GuestControlView(_GuestView):
    """Carry out one command on one of the suite's devices."""

    url = "/guest-suite/{token}/control"
    name = "guest_suite:control"

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(hass)
        self._recent: dict[str, deque[float]] = {}

    def _too_many(self, stay_id: str) -> bool:
        now = time.monotonic()
        recent = self._recent.setdefault(stay_id, deque())
        while recent and recent[0] < now - 60:
            recent.popleft()
        if len(recent) >= MAX_COMMANDS_PER_MINUTE:
            return True
        recent.append(now)
        return False

    async def post(self, request: web.Request, token: str) -> web.Response:
        manager, stay = self._find(token)
        if stay is None or manager.status(stay) != "active":
            return self._json({"error": "ended"}, HTTPStatus.FORBIDDEN)
        if self._too_many(stay["id"]):
            return self._json({"error": "slow_down"}, HTTPStatus.TOO_MANY_REQUESTS)
        if (request.content_length or 0) > 1000:
            return self._json({"error": "bad_request"}, HTTPStatus.BAD_REQUEST)
        try:
            body = json.loads(await request.text())
            entity_id = allowed_entities(manager, stay)[body["key"]]
            domain, service, data = build_call(
                manager, entity_id, body.get("command"), body.get("value")
            )
        except (ValueError, KeyError, TypeError, AttributeError, BadCommand):
            return self._json({"error": "bad_request"}, HTTPStatus.BAD_REQUEST)
        try:
            await self.hass.services.async_call(
                domain, service, {**data, "entity_id": entity_id}, blocking=True
            )
        except (HomeAssistantError, vol.Invalid):
            return self._json({"error": "device"}, HTTPStatus.BAD_GATEWAY)
        if domain == "lock":
            self.hass.bus.async_fire(
                "logbook_entry",
                {
                    "name": "Guest Suite",
                    "message": f"{service}ed this with {stay['guest_name']}'s link",
                    "domain": DOMAIN,
                    "entity_id": entity_id,
                },
            )
        return self._json({"ok": True})


async def async_register_views(hass: HomeAssistant) -> None:
    hass.http.register_view(GuestPageView(hass))
    hass.http.register_view(GuestManifestView(hass))
    hass.http.register_view(GuestIconView(hass))
    hass.http.register_view(GuestStateView(hass))
    hass.http.register_view(GuestControlView(hass))
