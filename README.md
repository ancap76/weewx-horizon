# weewx-horizon

![Horizon dashboard](docs/screenshot.png)

*Horizon at 1440 px wide, shown with simulated station data.*

**Horizon** is a one-page dashboard skin for [WeeWX](https://weewx.com) 5.1+. It has a sky hero that follows the time of day, and every station measure is shown the same way: label · value · unit · a coloured scale with a marker · a one-line note.

- Rendered on the server by Cheetah, so the page works with JavaScript turned off.
- `horizon.js` polls `data.json` and updates values, markers, the wind compass and the sun or moon position in place. It uses no frameworks.
- The hero gradient changes with the sun's altitude (night, twilight, day) and is desaturated when the sky is overcast.
- Visitors can switch °F/°C, mph/km/h, inHg/hPa and in/mm. Their choice is saved in their browser.
- A **stale** chip appears on a card when the station stops updating.
- Visitors can drag tiles to rearrange them, or use the arrow keys on a tile's handle. Each browser keeps its own layout, and **Reset layout** restores the default.
- Optional extras: a 5-day forecast, air quality and pollen, the latest earthquake, solar/battery tiles, a radar embed, and live MQTT loop data.
- Page weight is about 100 KB, including self-hosted Geist fonts. The radar embed is not counted.

## Requirements

- WeeWX 5.1 or later with the `wview_extended` schema (the default since WeeWX 4).
- Python `ephem` (PyEphem) for the sun altitude, the moon on the arc and moonrise/moonset. Without it the page still works but falls back to sunrise and sunset only.
  - Debian/Ubuntu package install: `sudo apt install python3-ephem`
  - pip install: `pip install ephem` inside the WeeWX virtual environment

## Install

```bash
weectl extension install https://github.com/ancap76/weewx-horizon/archive/refs/heads/main.zip
sudo systemctl restart weewx
```

The installer:

1. copies the skin to `skins/Horizon/` and `horizon.py` and `horizon_fetch.py` to `bin/user/`
2. adds the report to `weewx.conf`:
   ```ini
   [StdReport]
       [[Horizon]]
           skin = Horizon
           HTML_ROOT = public_html/horizon    # i.e. <your HTML_ROOT>/horizon
           enable = true
   ```
3. adds the `user.horizon_fetch.HorizonFetch` service to `restful_services`, plus a `[HorizonFetch]` section

The page appears at `<your weewx web root>/horizon/` after the next archive interval. On a Debian package install that is usually `http://<host>/weewx/horizon/`.

To remove it: `weectl extension uninstall horizon`

### Running alongside another skin (for example DivumWX)

Horizon writes only into its own `horizon/` folder, so it can run alongside your current skin. The footer links default to `../`. Point them at your existing pages in `skins/Horizon/skin.conf`:

```ini
[Extras]
    [[nav]]
        Charts = /divumwx/#charts
        Records = /divumwx/#records
```

## Configuration

All options live in `skins/Horizon/skin.conf` under `[Extras]`. You can override any of them in `weewx.conf` under `[StdReport] [[Horizon]] [[[Extras]]]`, which survives skin upgrades.

| Option | Default | What it does |
|---|---|---|
| `station_name` | `[Station] location` | Name in the hero |
| `place` | empty | Short place line, e.g. `Kings Gap, PA` |
| `refresh_seconds` | `60` | How often the browser polls `data.json` |
| `hide` | empty | Row ids to hide, e.g. `cloudbase, lightning, aod` |
| `radar_url` | Windy radar | Iframe URL; `{lat}` and `{lon}` are filled in. A RainViewer example is in `skin.conf` |
| `show_radar` | `true` | Set to `false` to drop the radar iframe |
| `wind_spread_minutes` | `10` | Window for the translucent wind-direction spread on the compass |
| `mqtt_ws_url` | empty | Websocket URL of your MQTT broker (e.g. `wss://host:9001`) for 2–5 s updates |
| `mqtt_topic` | `weather/loop` | Topic that weewx-mqtt publishes loop packets to |
| `[[nav]]` | `../` for each | Footer links, `Label = URL` |
| `[[scales]]` | see below | Scale range per row: `id = min, max, unit` |
| `[[external]]` | see below | Optional data files: `name = file, max_age_seconds` |

Row ids: `outTemp dewpoint outHumidity barometer cloudbase windGust air_density rain rainRate ET vpd lightning radiation UV illuminance o3 no2 so2 pm2_5 aod`.

Default display units come from `[Units] [[Groups]]` in `skin.conf` (US units). Scale ranges are converted to whatever unit is being displayed.

### Default scales

| Row | Range | Note shown |
|---|---|---|
| Temperature | 0–100 °F | range today |
| Dew point | 0–80 °F | spread to temperature |
| Humidity | 0–100 % (30–60 % band highlighted) | today's min/max |
| Pressure | 28.5–31.5 inHg | 3-hour trend |
| Cloud base | 0–10,000 ft | cloud cover in oktas (from forecast) |
| Gust | 0–50 mph | today's max, wind run |
| Air density | 1.10–1.35 kg/m³ | calculated from station pressure, temperature and humidity |
| Rain today | 0–2 in | last 24 h, month, year |
| Rain rate | 0–2 in/h | last rain and that day's total |
| ET | 0–3 mm | last hour |
| VPD | 0–2 kPa (0.4–0.8 ideal band) | low / ideal / high |
| Lightning | 0–50 strikes | last strike date and distance |
| Solar radiation | 0–1200 W/m² | today's max |
| UV | 0–12, EPA colours | today's max |
| Illuminance | 0–100,000 lux | sunshine today, or "estimated from radiation" |
| Air pollutants | 0 to the WHO 2021 guideline | % of guideline and the data source |

If a sensor is missing, its row shows "—" and "No sensor" instead of disappearing. Use `hide` to remove a row.

## External data (`horizon_fetch`)

These cards use data your station doesn't measure. The installed `HorizonFetch` service updates them in a background thread, so it never delays archive records or reports. Each file is optional. If a file is missing or older than its `max_age`, the card shows "—" / "No data".

| File | Source | Default refresh |
|---|---|---|
| `forecast.json` | [Open-Meteo](https://open-meteo.com) forecast (no key) | 1 h |
| `airquality.json` | Open-Meteo air quality (no key); pollen from Open-Meteo (Europe only) or Google Pollen API | 1 h |
| `quake.json` | [USGS](https://earthquake.usgs.gov/earthquakes/feed/) M2.5+ past day | 15 min |
| `solar.json` | **you provide it**: inverter, Home Assistant, etc. | — |

```ini
[HorizonFetch]
    enable = true
    # html_root = /var/www/html/weewx/horizon   # default: the Horizon report's HTML_ROOT
    forecast_interval = 3600
    airquality_interval = 3600
    quake_interval = 900
    quake_mode = latest          # latest | nearest | largest
    quake_min_magnitude = 2.5
    pollen_api_key = ""          # Google Pollen API key (needed for pollen in North America)
```

To test the fetcher by hand:

```bash
# Debian/Ubuntu package install:
sudo python3 /etc/weewx/bin/user/horizon_fetch.py --config /etc/weewx/weewx.conf --once
# pip install (run inside the WeeWX virtual environment):
python3 ~/weewx-data/bin/user/horizon_fetch.py --config ~/weewx-data/weewx.conf --once
```

If you'd rather use cron than the service, remove `user.horizon_fetch.HorizonFetch` from `restful_services` and run the command above with `--once` from cron.

### solar.json

Write this file to the Horizon `HTML_ROOT` from whatever reads your inverter. `battery_kw` is positive while charging. The format is in [`examples/solar.json`](examples/solar.json):

```json
{"generated": 1796154000, "pv_kw": 1.24, "load_kw": 0.82, "battery_pct": 78, "battery_kw": 0.42, "grid_kw": 0.0, "today_kwh": 3.1}
```

[`examples/`](examples) also has sample `forecast.json`, `airquality.json` and `quake.json` files. Drop them into `HTML_ROOT` to preview the cards before the fetcher has run. Update `generated` to the current time first, or they will be treated as stale.

## Live updates

- `data.json` is regenerated every archive interval. The page polls it every `refresh_seconds`.
- The clock and the sun/moon position update locally every 15 s.
- With `mqtt_ws_url` set, the page loads the MQTT.js client and subscribes to [weewx-mqtt](https://github.com/matthewwall/weewx-mqtt) loop packets. Temperature, wind, gust, rain rate, radiation and UV then update every few seconds. Your broker needs a websocket listener, and if the page is served over https it must be `wss://`.

## Files

```
skins/Horizon/
  skin.conf            options, units, scales
  index.html.tmpl      the dashboard (server-rendered)
  data.json.tmpl       same data as JSON for horizon.js
  horizon.css
  horizon.js           live refresh, unit toggle, sun/marker positioning
  fonts/               Geist + Geist Mono (OFL 1.1), Latin subset
bin/user/
  horizon.py           search-list extension ($hz): builds the data model
  horizon_fetch.py     forecast / air quality / earthquake fetcher (service + CLI)
install.py             weectl extension installer
examples/              sample external data files
```

`horizon.py` builds one data model that both templates use. The HTML and the JSON therefore always agree, and the browser re-formats the same `{value, unit}` pairs when units are switched.

## Notes

- Weather condition icons are not included yet. The hero shows the condition as text.
- `horizon.css` and `horizon.js` are copied on every report run and linked with a content hash, so changes show up without restarting WeeWX or clearing the browser cache.
- Pollen in North America needs a Google Pollen API key. Open-Meteo's pollen data covers Europe only.

## License

MIT; see [LICENSE](LICENSE). The Geist fonts are © Vercel and licensed under the SIL Open Font License 1.1 ([fonts/OFL.txt](skins/Horizon/fonts/OFL.txt)).
