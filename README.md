# Guest Suite

Register who is staying in your guest suite, and get a link that lets them control the
suite's lights and climate for exactly as long as they stay.

- **Registering** takes a name and two dates. The stay goes on your bookings calendar,
  and overlapping bookings are refused.
- **The guest's link** opens a phone-friendly page. There is no app, account or password.
  Before check-in it says when it opens, and after check-out it stops working.
- **Guests reach only the devices you choose.** They never get a Home Assistant login.
  Every tap is checked by the server against the stay's dates and your list of devices.
  Locks, doors and cameras can't be added.

## Install

1. Marketplace (HACS) → Custom repositories → add this repository as an **Integration**,
   download it, and restart Home Assistant.
2. Settings → Devices & services → Add integration → **Guest Suite**.
3. Add the card to a dashboard:

```yaml
type: custom:guest-suite-card
```

You need an external address set under Settings → System → Network, ideally https.

## Actions

| Action | What it does |
|---|---|
| `guest_suite.register` | Book a stay. Returns the stay with its `link`. |
| `guest_suite.update` | Change a stay. The link stays the same. |
| `guest_suite.cancel` | Stop the link at once and remove the booking. |
| `guest_suite.list` | Current and coming stays with their links. |

## Good to know

- Anyone who has the link can use it during the stay, so send it only to your guest.
- Change or cancel stays from the card. Editing the calendar by hand does not change the link.
- Details of a stay are deleted from this integration 30 days after check-out. The
  calendar entry stays.

## Tests

`pip install pytest-homeassistant-custom-component && pytest`
