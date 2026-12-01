# Changelog

## 1.1.0 — 2026-12-01

- Tiles can be rearranged by dragging the ⠿ handle (mouse or touch), within or between
  columns. Keyboard: focus a handle and use the arrow keys. The layout is saved per
  browser; "Reset layout" in the footer restores the default.
- The tile area is now three independent columns, so tiles stack without gaps.
- Fixed the hero temperature: the digits and decimal point overlapped (e.g. "47.1").

## 1.0.0 — 2026-12-01

First release.

- One-page dashboard: sky hero (temperature, sun/moon arc, 5-day forecast) plus
  Atmosphere, Wind, Water, Light and Air cards, and Moon, Lightning, Earthquake and Radar tiles.
- Every measure is shown as label · value · unit · coloured scale with marker · note.
- Server-rendered by Cheetah, so it works with JavaScript off; `horizon.js` polls `data.json`
  for live updates.
- Client-side unit toggle (°F/°C, mph/km/h, inHg/hPa, in/mm), stored per browser.
- Hero sky gradient follows the sun's altitude (night, twilight, day); desaturated when overcast.
- Stale-data chip when the station stops updating.
- Optional live loop data over MQTT websockets (weewx-mqtt).
- `horizon_fetch` service: Open-Meteo forecast and air quality, USGS earthquakes,
  optional Google Pollen API.
