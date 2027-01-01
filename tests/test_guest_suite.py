"""End to end: real HTTP, a real local calendar, practice devices."""

from base64 import b64encode
from datetime import date, timedelta
from io import BytesIO
import json

from PIL import Image
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_mock_service,
)

from custom_components.guest_suite.http import entity_key
from custom_components.guest_suite.jewish import rest_days
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.setup import async_setup_component
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

LAMP, PLUG, AC = "light.lamp", "switch.plug", "climate.ac"


@pytest.fixture
async def suite(hass, freezer, hass_client_no_auth, tmp_path):
    hass.config.config_dir = str(tmp_path)
    (tmp_path / ".storage").mkdir()
    hass.config.units = US_CUSTOMARY_SYSTEM
    await hass.config.async_set_time_zone("America/New_York")
    await hass.config.async_update(external_url="https://ha.example.com")
    freezer.move_to("2027-01-10 17:00:00+00:00")  # noon in New York
    cal = MockConfigEntry(
        domain="local_calendar",
        data={"calendar_name": "Suite", "storage_key": "suite"},
    )
    cal.add_to_hass(hass)
    assert await hass.config_entries.async_setup(cal.entry_id)
    hass.states.async_set(
        LAMP,
        "on",
        {"brightness": 128, "supported_color_modes": ["brightness"]},
    )
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(
        AC,
        "cool",
        {
            "hvac_modes": ["off", "cool", "heat"],
            "fan_modes": ["auto", "low"],
            "min_temp": 46,
            "max_temp": 86,
            "temperature": 70,
        },
    )
    (tmp_path / "www").mkdir()
    picture = BytesIO()
    Image.new("RGB", (300, 300), "red").save(picture, "PNG")
    (tmp_path / "www" / "icon.txt").write_bytes(b64encode(picture.getvalue()))
    hass.states.async_set("weather.home", "rainy", {"temperature": 41.6, "humidity": 80})
    hass.states.async_set("lock.front", "locked")
    hass.states.async_set("light.kitchen", "on")
    hass.states.async_set("lock.back", "locked")
    hass.states.async_set("cover.garage", "closed")
    hass.states.async_set(
        "media_player.tv", "playing", {"supported_features": 5, "volume_level": 0.2}
    )
    hass.states.async_set("vacuum.v", "docked", {"supported_features": 8192})
    assert await async_setup_component(hass, "guest_suite", {})
    entry = MockConfigEntry(
        domain="guest_suite",
        data={
            "title": "The Suite",
            "calendar": "calendar.suite",
            "entities": [LAMP, PLUG, AC, "lock.front", "media_player.tv", "vacuum.v", "cover.garage"],
            "logo": "/local/logo.svg",
            "icon": "/local/icon.txt",
            "weather": "weather.home",
            "info": "@shabbos\n{{ states('switch.plug') }}\n\nDoor | {{ states('lock.front') }}\n# Later\nA | b",
            "labels": "light.lamp: Bedside lamp",
            "check_in_time": "15:00:00",
            "check_out_time": "11:00:00",
            "min_temp": 62,
            "max_temp": 80,
            "welcome": "Wi-Fi: hello",
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    return await hass_client_no_auth()


async def act(hass, service, **data):
    return await hass.services.async_call(
        "guest_suite", service, data, blocking=True, return_response=True
    )


async def book(hass, a="2027-01-10", b="2027-01-12", **kw):
    kw = {"lock_access": True, **kw}
    return await act(
        hass, "register", guest_name="Sam", check_in=a, check_out=b, **kw
    )


async def events(hass):
    r = await hass.services.async_call(
        "calendar",
        "get_events",
        {
            "entity_id": "calendar.suite",
            "start_date_time": "2027-01-01 00:00:00",
            "end_date_time": "2027-02-01 00:00:00",
        },
        blocking=True,
        return_response=True,
    )
    return [(e["start"], e["end"]) for e in r["calendar.suite"]["events"]]


def path(stay):
    assert stay["link"].startswith("https://ha.example.com/guest-suite/")
    return stay["link"].removeprefix("https://ha.example.com")


async def state(client, stay):
    return await (await client.get(path(stay) + "/state")).json()


async def test_link_follows_the_stay(hass, suite, freezer):
    stay = await book(hass)
    assert (await state(suite, stay))["status"] == "upcoming"
    assert "entities" not in await state(suite, stay)
    lamp_call = {"key": "x", "command": "off"}
    assert (await suite.post(path(stay) + "/control", json=lamp_call)).status == 403

    freezer.move_to("2027-01-10 20:00:00+00:00")  # 3 PM
    data = await state(suite, stay)
    assert data["status"] == "active"
    assert [e["name"] for e in data["entities"]] == [
        "Bedside lamp",
        "plug",
        "ac",
        "front",
        "tv",
        "v",
    ]
    assert data["info"] == [
        {"label": "", "value": "off"},
        {"label": "Door", "value": "locked"},
        {"heading": "Later"},
        {"label": "A", "value": "b"},
    ]
    assert data["look"] == "shabbos"
    text = json.dumps(data)
    assert "light.lamp" not in text and "lock.front" not in text and "token" not in text
    assert (data["entities"][2]["min"], data["entities"][2]["max"]) == (62, 80)

    freezer.move_to("2027-01-12 15:59:00+00:00")
    assert (await state(suite, stay))["status"] == "active"
    freezer.move_to("2027-01-12 16:00:00+00:00")  # 11 AM
    assert await state(suite, stay) == {"status": "ended", "title": "The Suite"}
    assert (await suite.post(path(stay) + "/control", json=lamp_call)).status == 403
    assert (await act(hass, "list"))["stays"] == []


async def test_controls_only_what_is_offered(hass, suite, freezer):
    stay = await book(hass)
    freezer.move_to("2027-01-10 21:00:00+00:00")
    on = async_mock_service(hass, "light", "turn_on")
    off = async_mock_service(hass, "light", "turn_off")
    temp = async_mock_service(hass, "climate", "set_temperature")
    mode = async_mock_service(hass, "climate", "set_hvac_mode")
    unlock = async_mock_service(hass, "lock", "unlock")
    keys = {e["name"]: e["key"] for e in (await state(suite, stay))["entities"]}

    async def send(key, command, value=None):
        r = await suite.post(
            path(stay) + "/control",
            json={"key": key, "command": command, "value": value},
        )
        return r.status

    lamp, ac = keys["Bedside lamp"], keys["ac"]
    assert await send(lamp, "off") == 200
    assert off[0].data["entity_id"] in (LAMP, [LAMP])
    assert await send(lamp, "brightness", 40) == 200
    assert on[0].data["brightness_pct"] == 40
    assert await send(ac, "temperature", 90) == 200
    assert temp[0].data["temperature"] == 80
    assert await send(ac, "mode", "heat") == 200
    assert mode[0].data["hvac_mode"] == "heat"

    from custom_components.guest_suite.http import entity_key

    for bad in (
        (keys["front"], "off"),
        (keys["front"], "open"),
        (entity_key("lock.back"), "unlock"),
        (entity_key("cover.garage"), "on"),
        (keys["tv"], "next"),
        (keys["tv"], "off"),
        (keys["v"], "dock"),
        (entity_key("light.kitchen"), "off"),
        ("light.lamp", "off"),
        (lamp, "toggle"),
        (lamp, "brightness", "nan"),
        (ac, "mode", "explode"),
        (ac, "off"),
        ({"a": 1}, "off"),
    ):
        assert await send(*bad) == 400, bad
    for raw in ("", "[]", "null", '{"key":"%s","command":"brightness","value":NaN}' % lamp):
        assert (await suite.post(path(stay) + "/control", data=raw)).status == 400
    assert not unlock and len(off) == 1

    log = async_capture_events(hass, "logbook_entry")
    volume = async_mock_service(hass, "media_player", "volume_set")
    clean = async_mock_service(hass, "vacuum", "start")
    assert await send(keys["front"], "unlock") == 200
    assert unlock[0].data["entity_id"] in ("lock.front", ["lock.front"])
    assert "Sam" in log[0].data["message"]
    assert await send(keys["tv"], "volume", 250) == 200
    assert volume[0].data["volume_level"] == 1
    assert await send(keys["v"], "start") == 200 and clean

    freezer.move_to("2027-01-12 16:00:00+00:00")
    assert await send(keys["front"], "unlock") == 403
    assert len(unlock) == 1


async def test_wrong_link(hass, suite):
    real = await suite.get(path(await book(hass)))
    assert "/local/logo.svg" in await real.text()
    assert await (await suite.get("/guest-suite/nope/state")).json() == {
        "status": "ended"
    }
    r = await suite.post("/guest-suite/nope/control", json={})
    assert r.status == 403
    page = await suite.get("/guest-suite/nope")
    assert page.status == 200 and "logo.svg" not in await page.text()
    assert page.headers["Referrer-Policy"] == "no-referrer"


async def test_too_many_commands(hass, suite, freezer):
    stay = await book(hass)
    freezer.move_to("2027-01-10 21:00:00+00:00")
    codes = [(await suite.post(path(stay) + "/control", json={})).status for _ in range(61)]
    assert codes[59] == 400 and codes[60] == 429


async def test_bookings(hass, suite):
    stay = await book(hass, num_guests=2, phone="1")
    with pytest.raises(ServiceValidationError, match="already booked"):
        await book(hass, "2027-01-11", "2027-01-13")
    await book(hass, "2027-01-12", "2027-01-14")  # same-day changeover
    with pytest.raises(ServiceValidationError, match="after check-in"):
        await book(hass, "2027-01-20", "2027-01-20")
    with pytest.raises(ServiceValidationError, match="already over"):
        await book(hass, "2027-01-01", "2027-01-03")
    # longer would run into the next guest, a later hour does not
    with pytest.raises(ServiceValidationError, match="already booked"):
        await act(hass, "update", stay_id=stay["id"], check_out="2027-01-13")
    new = await act(hass, "update", stay_id=stay["id"], check_out_time="14:00")
    assert new["link"] == stay["link"]
    assert new["expires"] == "2027-01-12T14:00:00-05:00"
    moved = await act(
        hass, "update", stay_id=stay["id"], check_in="2027-01-15", check_out="2027-01-17"
    )
    assert moved["link"] == stay["link"]
    assert sorted(await events(hass)) == [
        ("2027-01-12", "2027-01-14"),
        ("2027-01-15", "2027-01-17"),
    ]


async def test_cancel_and_reload(hass, suite, freezer):
    stay = await book(hass)
    freezer.move_to("2027-01-10 21:00:00+00:00")
    entry = hass.config_entries.async_entries("guest_suite")[0]
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert (await state(suite, stay))["status"] == "ended"
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert (await state(suite, stay))["status"] == "active"
    assert await act(hass, "cancel", stay_id=stay["id"]) == {
        "cancelled": True,
        "calendar_event_removed": True,
    }
    assert (await state(suite, stay))["status"] == "ended"
    assert await events(hass) == []
    freezer.tick(timedelta(seconds=1))


async def test_setup_form(hass, suite):
    entry = hass.config_entries.async_entries("guest_suite")[0]
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    bad = await hass.config_entries.options.async_configure(
        flow["flow_id"], {**entry.data, "entities": [LAMP], "logo": "https://x/y.svg"}
    )
    assert bad["errors"] == {"logo": "not_local"}
    done = await hass.config_entries.options.async_configure(
        flow["flow_id"],
        {k: v for k, v in entry.data.items() if k not in ("labels", "welcome")}
        | {"title": "New", "entities": [LAMP]},
    )
    assert done["type"] == "create_entry"
    assert hass.data["guest_suite"].options["title"] == "New"
    assert hass.data["guest_suite"].options["labels"] == ""


async def test_notes_and_messages(hass, suite, freezer):
    stay = await book(hass, message="The heater is on", notes="paid")
    assert "message" not in await state(suite, stay)
    freezer.move_to("2027-01-10 21:00:00+00:00")
    seen = await state(suite, stay)
    assert seen["message"] == "The heater is on" and "paid" not in json.dumps(seen)
    await act(hass, "update", stay_id=stay["id"], message="Dinner at 7")
    await hass.services.async_call(
        "guest_suite", "house_notes", {"text": "Password: new"}, blocking=True
    )
    seen = await state(suite, stay)
    assert (seen["message"], seen["welcome"]) == ("Dinner at 7", "Password: new")
    listed = await act(hass, "list")
    assert listed["house_notes"] == "Password: new"
    assert hass.data["guest_suite"].options["title"] == "The Suite"
    assert len(await events(hass)) == 1


async def test_home_screen(hass, suite):
    stay = await book(hass)
    page = await (await suite.get(path(stay))).text()
    assert f'rel="manifest" href="{path(stay)}/manifest.json"' in page
    assert 'apple-mobile-web-app-title" content="Suite"' in page
    app = await (await suite.get(path(stay) + "/manifest.json")).json()
    assert app["start_url"] == path(stay) and app["display"] == "standalone"
    for icon in app["icons"]:
        r = await suite.get(icon["src"])
        picture = Image.open(BytesIO(await r.read()))
        assert f"{picture.width}x{picture.height}" == icon["sizes"]
        assert picture.getpixel((5, 5)) == (255, 0, 0)
    assert (await suite.get("/guest-suite/nope/manifest.json")).status == 404
    assert (await suite.get("/guest-suite/nope/icon.png")).status == 404


async def test_weather(hass, suite, freezer):
    calls = []

    async def forecast(call):
        calls.append(call)
        day = {"condition": "sunny", "temperature": 50 - 9 * len(calls), "templow": 30}
        return {"weather.home": {"forecast": [{**day, "datetime": "2027-01-10T17:00:00+00:00"}]}}

    hass.services.async_register(
        "weather", "get_forecasts", forecast, supports_response=SupportsResponse.ONLY
    )
    stay = await book(hass, check_in_time="00:00")
    seen = (await state(suite, stay))["weather"]
    assert seen["temperature"] == 41.6 and seen["days"][0]["high"] == 41
    await state(suite, stay)
    assert len(calls) == 1
    freezer.tick(timedelta(hours=1))
    assert (await state(suite, stay))["weather"]["days"][0]["high"] == 41
    hass.states.async_set("weather.home", "unavailable")
    assert (await state(suite, stay))["weather"] is None


async def test_lock_is_a_choice(hass, suite, freezer):
    unlock = async_mock_service(hass, "lock", "unlock")
    stay = await act(
        hass, "register", guest_name="Sam", check_in="2027-01-10", check_out="2027-01-12"
    )
    assert stay["lock_access"] is False
    assert (await act(hass, "list"))["locks"] == ["front"]
    freezer.move_to("2027-01-10 21:00:00+00:00")
    assert "lock" not in [e["type"] for e in (await state(suite, stay))["entities"]]
    order = {"key": entity_key("lock.front"), "command": "unlock"}
    assert (await suite.post(path(stay) + "/control", json=order)).status == 400
    await act(hass, "update", stay_id=stay["id"], lock_access=True)
    assert "lock" in [e["type"] for e in (await state(suite, stay))["entities"]]
    assert (await suite.post(path(stay) + "/control", json=order)).status == 200
    await act(hass, "update", stay_id=stay["id"], lock_access=False)
    assert (await suite.post(path(stay) + "/control", json=order)).status == 400
    assert len(unlock) == 1


async def test_before_the_stay(hass, suite, freezer):
    async def forecast(call):
        days = [{"datetime": f"2027-01-{d}T17:00:00+00:00", "temperature": d, "templow": 1} for d in range(10, 16)]
        return {"weather.home": {"forecast": days}}

    hass.services.async_register(
        "weather", "get_forecasts", forecast, supports_response=SupportsResponse.ONLY
    )
    stay = await book(hass, "2027-01-13", "2027-01-18")
    data = await state(suite, stay)
    assert data["rest"] == []  # nothing without the Jewish Calendar integration
    await hass.config.async_update(latitude=40.67, longitude=-73.94)
    jewish = MockConfigEntry(domain="jewish_calendar", data={"diaspora": True, "language": "en"})
    jewish.add_to_hass(hass)
    assert await hass.config_entries.async_setup(jewish.entry_id)
    data = await state(suite, stay)
    assert data["status"] == "upcoming"
    assert [d["date"] for d in data["weather"]["days"]] == ["2027-01-13", "2027-01-14", "2027-01-15"]
    assert data["info"] == [{"label": "", "value": "off"}]
    assert not {"entities", "welcome", "message"} & set(data)
    [shabbos] = data["rest"]
    assert shabbos["kind"] == shabbos["last"] == "Shabbos"
    assert shabbos["name"].startswith("פרשת ")
    assert shabbos["candles"] == ["2027-01-15T16:35:00-05:00"]
    assert shabbos["ends"] == "2027-01-16T17:39:00-05:00"

    def rest(a, b):
        return rest_days(hass, date.fromisoformat(a), date.fromisoformat(b))

    assert rest("2027-01-10", "2027-01-15") == []  # gone before Shabbos
    assert rest("2027-01-01", "2027-01-02")[0]["ends"] == "2027-01-02T17:25:00-05:00"
    [pesach] = rest("2027-04-22", "2027-04-25")
    assert (pesach["kind"], pesach["last"]) == ("Yom Tov", "Shabbos")
    assert len(pesach["candles"]) == 3
    assert pesach["ends"].startswith("2027-04-24T20:")
