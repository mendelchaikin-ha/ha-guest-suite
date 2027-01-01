# Guest Suite

Register who is staying in your guest suite, and get a link that lets them control the
suite's lights and climate for exactly as long as they stay.

- **Registering** takes a name and two dates. The stay goes on your bookings calendar,
  and overlapping bookings are refused.
- **The guest's link** opens a phone-friendly page. There is no app, account or password.
  Before the stay it shows the dates, the forecast for those days and, with the Jewish
  Calendar integration, Shabbos and Yom Tov times. After the stay it stops working.
- **Guests reach only the devices you choose.** They never get a Home Assistant login.
  Every tap is checked by the server against the stay's dates and your list of devices.
  Garage doors, alarms and cameras can't be added. A lock can, and then each reservation has
  a checkbox for it, off by default. Opening it takes two taps and is written in the logbook.

## Install

1. Marketplace (HACS) → Custom repositories → add this repository as an **Integration**,
   download it, and restart Home Assistant.
2. Settings → Devices & services → Add integration → **Guest Suite**.
3. Add the card to a dashboard:

```yaml
type: custom:guest-suite-card
```

You need an external address set under Settings → System → Network, ideally https.

## Your own look

Put a logo and a CSS file in Home Assistant's `www` folder and enter their `/local/…` paths in
the integration's settings. The page's colors are CSS variables: `--bg`, `--card`, `--ink`,
`--soft`, `--line`, `--accent`, `--on`, `--lit`, `--litbg`, `--bad`.

The **Today's information** setting takes a template for the top of the page, such as the
weather, the date or candle lighting times. Write `Label | value` for a labelled line.

A plain line goes in the top corner, `# Heading` starts a list further down, and `@name` sets
`data-look="name"` on the page so your style sheet can switch looks, for a holiday for example.
With `@shabbos`, a lock that is offline reads "Off for Shabbos" ("Off for Yom Tov" when a label starts with Yom Tov),
for homes that take a lock's batteries out.
Choose a **weather** entity to show the weather and the next few days.

Group lights by room in **Names guests see**: `light.lamp: Bedroom / Bedside lamp`.

## On a guest's home screen

The page offers to add itself to the home screen on iPhone and Android, where it opens like an
app. Set your own **App icon**: a square PNG in `www`, or a `.txt` file holding it as base64.

## Notes

The card has one note for every guest, such as the Wi-Fi password, and a message for each
guest. A changed message shows on the guest's page within seconds while it is open.

## Actions

| Action | What it does |
|---|---|
| `guest_suite.register` | Book a stay. Returns the stay with its `link`. |
| `guest_suite.update` | Change a stay. The link stays the same. |
| `guest_suite.cancel` | Stop the link at once and remove the booking. |
| `guest_suite.house_notes` | Replace the note every guest sees. |
| `guest_suite.list` | Current and coming stays with their links. |

## Good to know

- Anyone who has the link can use it during the stay, so send it only to your guest.
- Change or cancel stays from the card. Editing the calendar by hand does not change the link.
- Details of a stay are deleted from this integration 30 days after check-out. The
  calendar entry stays.

## Tests

`pip install pytest-homeassistant-custom-component && pytest`
