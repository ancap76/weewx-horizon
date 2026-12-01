#
#    Copyright (c) 2026 Matt (ancap76)
#
#    See the file LICENSE for your full rights.
#
"""Search-list extension for the Horizon WeeWX skin.

Builds a single data model that is used by both templates:

  * index.html.tmpl renders it server-side (the page works with JavaScript off)
  * data.json.tmpl serializes it for horizon.js, which polls it for live updates

Every value is carried as {"v": number, "u": unit} in the skin's display units.
horizon.js uses the same structure to re-format values when the visitor toggles
units, so the server and the client always agree on what a row means.

Add to skin.conf:

    [CheetahGenerator]
        search_list_extensions = user.horizon.Horizon
"""

import datetime
import hashlib
import html
import json
import logging
import math
import os
import time

import weewx
import weewx.almanac
import weewx.tags
import weewx.units
from weewx.cheetahgenerator import SearchList
from weewx.units import ValueTuple
from weeutil.weeutil import option_as_list, to_bool, to_float, to_int

log = logging.getLogger(__name__)

VERSION = "1.1.1"

# -----------------------------------------------------------------------------
# Constants
# -----------------------------------------------------------------------------

GRADIENTS = {
    'temp': 'linear-gradient(90deg,#5b7cfa,#55c1e0,#8be0b0,#ffd98a,#ff8f7a)',
    'humidity': 'linear-gradient(90deg,rgba(255,217,138,.5) 0 30%,#8be0b0 30% 60%,'
                'rgba(127,168,255,.5) 60%)',
    'pressure': 'linear-gradient(90deg,#7fa8ff,#8be0b0 50%,#ffd98a)',
    'cloudbase': 'linear-gradient(90deg,#6f8093,#a9b6c4,#eef2f6)',
    'gust': 'linear-gradient(90deg,#8fd3f4,#7fa8ff 50%,#c7c2ff 75%,#ff8f7a)',
    'density': 'linear-gradient(90deg,#ffb38a,#8fd3f4)',
    'rain': 'linear-gradient(90deg,rgba(127,168,255,.25),#7fa8ff 60%,#5b7cfa)',
    'et': 'linear-gradient(90deg,#8be0b0,#ffd98a)',
    'vpd': 'linear-gradient(90deg,rgba(127,168,255,.5) 0 20%,#8be0b0 20% 40%,'
           'rgba(255,179,138,.6) 40%)',
    'lightning': 'linear-gradient(90deg,rgba(255,224,102,.25),#ffe066 50%,#ff8f7a)',
    'radiation': 'linear-gradient(90deg,rgba(255,217,138,.2),#ffd98a 60%,#ffb38a)',
    'uv': 'linear-gradient(90deg,#7bd389 0 25%,#f5c84c 25% 50%,#f2a65a 50% 66.7%,'
          '#ef6b4a 66.7% 91.7%,#a675e0 91.7%)',
    'lux': 'linear-gradient(90deg,#3d4b5c,#ffd98a 70%,#fff4d6)',
    'air': 'linear-gradient(90deg,#8be0b0,#ffd98a,#ff8f7a)',
    'aod': 'linear-gradient(90deg,#8be0b0,#ffd98a 40%,#ff8f7a)',
}

# Default scale ranges: (min, max, unit). Overridable in skin.conf [Extras][[scales]].
DEFAULT_SCALES = {
    'outTemp': (0, 100, 'degree_F'),
    'dewpoint': (0, 80, 'degree_F'),
    'outHumidity': (0, 100, 'percent'),
    'barometer': (28.5, 31.5, 'inHg'),
    'cloudbase': (0, 10000, 'foot'),
    'windGust': (0, 50, 'mile_per_hour'),
    'air_density': (1.10, 1.35, 'kg_per_meter_cubed'),
    'rain': (0, 2, 'inch'),
    'rainRate': (0, 2, 'inch_per_hour'),
    'ET': (0, 3, 'mm'),
    'vpd': (0, 2, 'kPa'),
    'lightning': (0, 50, 'count'),
    'radiation': (0, 1200, 'watt_per_meter_squared'),
    'UV': (0, 12, 'uv_index'),
    'illuminance': (0, 100000, 'lux'),
    'aod': (0, 1, 'unitless'),
}

# WHO 2021 air-quality guideline levels, µg/m³ (O3 is the 8-hour peak guideline).
WHO_GUIDELINE = {'o3': 100.0, 'no2': 25.0, 'so2': 40.0, 'co': 4000.0,
                 'pm2_5': 15.0, 'pm10_0': 45.0}

# Units horizon.js knows how to display. Decimals and labels are taken from the
# skin's [Units][[StringFormats]] / [[Labels]] when present; these are fallbacks.
UNIT_DEFAULTS = {
    'degree_F': (1, '°F'), 'degree_C': (1, '°C'),
    'mile_per_hour': (1, ' mph'), 'km_per_hour': (1, ' km/h'),
    'meter_per_second': (1, ' m/s'), 'knot': (1, ' kn'),
    'inHg': (2, ' inHg'), 'mbar': (1, ' hPa'), 'hPa': (1, ' hPa'), 'kPa': (2, ' kPa'),
    'mmHg': (1, ' mmHg'),
    'inch': (2, ' in'), 'mm': (1, ' mm'), 'cm': (2, ' cm'),
    'inch_per_hour': (2, ' in/h'), 'mm_per_hour': (1, ' mm/h'), 'cm_per_hour': (2, ' cm/h'),
    'foot': (0, ' ft'), 'meter': (0, ' m'),
    'mile': (1, ' mi'), 'km': (1, ' km'),
    'percent': (0, '%'), 'watt_per_meter_squared': (0, ' W/m²'),
    'uv_index': (1, ''), 'lux': (0, ' lux'), 'count': (0, ''),
    'degree_compass': (0, '°'), 'kg_per_meter_cubed': (3, ' kg/m³'),
    'microgram_per_meter_cubed': (1, ' µg/m³'), 'unitless': (2, ''),
    'kilowatt': (2, ' kW'), 'kilowatt_hour': (1, ' kWh'),
}

# Units whose decimals/labels should come from weewx's own formatter.
WEEWX_FORMATTED = {'degree_F', 'degree_C', 'mile_per_hour', 'km_per_hour', 'meter_per_second',
                   'knot', 'inHg', 'mbar', 'hPa', 'kPa', 'mmHg', 'inch', 'mm', 'cm',
                   'inch_per_hour', 'mm_per_hour', 'cm_per_hour', 'foot', 'meter', 'mile', 'km'}

# Large values in these units are shown without decimals and with thousands separators.
GROUPED_UNITS = {'foot', 'meter', 'mile', 'km', 'lux'}

BEAUFORT = [(0.5, 'calm'), (1.6, 'light air'), (3.4, 'light breeze'), (5.5, 'gentle breeze'),
            (8.0, 'moderate breeze'), (10.8, 'fresh breeze'), (13.9, 'strong breeze'),
            (17.2, 'near gale'), (20.8, 'gale'), (24.5, 'strong gale'), (28.5, 'storm'),
            (32.7, 'violent storm'), (float('inf'), 'hurricane force')]

ORDINALS = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE',
            'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW']

# Hero sky gradients (top, middle, bottom).
SKY_NIGHT = ('#0b1424', '#16233a', '#1f2c44')
SKY_TWILIGHT = ('#1d2f52', '#5a5b7a', '#c08a6e')
SKY_DAY = ('#203a5a', '#3d5a78', '#8c7b72')

# EPA AQI breakpoints (2024 PM2.5 revision): (conc_lo, conc_hi, aqi_lo, aqi_hi)
AQI_PM25 = [(0.0, 9.0, 0, 50), (9.1, 35.4, 51, 100), (35.5, 55.4, 101, 150),
            (55.5, 125.4, 151, 200), (125.5, 225.4, 201, 300), (225.5, 325.4, 301, 500)]
AQI_PM10 = [(0, 54, 0, 50), (55, 154, 51, 100), (155, 254, 101, 150),
            (255, 354, 151, 200), (355, 424, 201, 300), (425, 604, 301, 500)]
AQI_NAMES = [(50, 'good'), (100, 'moderate'), (150, 'unhealthy for sensitive groups'),
             (200, 'unhealthy'), (300, 'very unhealthy'), (float('inf'), 'hazardous')]


# -----------------------------------------------------------------------------
# Small helpers
# -----------------------------------------------------------------------------

def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def hm(ts):
    """Format a timestamp as local HH:MM."""
    return time.strftime('%H:%M', time.localtime(ts)) if ts else '—'


def dmon(ts):
    """Format a timestamp as local '9 Dec'."""
    if not ts:
        return '—'
    t = time.localtime(ts)
    return '%d %s' % (t.tm_mday, time.strftime('%b', t))


def duration(seconds):
    """'2 h 22 m' style duration."""
    seconds = max(0, int(seconds))
    h, m = divmod(seconds // 60, 60)
    return '%d h %02d m' % (h, m) if h else '%d m' % m


def mix(c1, c2, t):
    """Linear blend of two #rrggbb colours."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return '#%02x%02x%02x' % tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def sky_colors(alt):
    """Hero gradient stops for a solar altitude in degrees (None -> day)."""
    if alt is None:
        return list(SKY_DAY)
    if alt <= -9:
        return list(SKY_NIGHT)
    if alt < -3:
        t = (alt + 9) / 6.0
        return [mix(SKY_NIGHT[i], SKY_TWILIGHT[i], t) for i in range(3)]
    if alt <= 0:
        return list(SKY_TWILIGHT)
    if alt < 5:
        t = alt / 5.0
        return [mix(SKY_TWILIGHT[i], SKY_DAY[i], t) for i in range(3)]
    return list(SKY_DAY)


def sky_phase(alt):
    if alt is None:
        return 'day'
    if alt < -6:
        return 'night'
    if alt <= 2:
        return 'twilight'
    return 'day'


def svp_kpa(t_c):
    """Saturation vapour pressure (Tetens), kPa."""
    return 0.6108 * math.exp(17.27 * t_c / (t_c + 237.3))


def epa_aqi(conc, table):
    if conc is None:
        return None
    conc = max(0.0, conc)
    for c_lo, c_hi, a_lo, a_hi in table:
        if conc <= c_hi:
            return round((a_hi - a_lo) / (c_hi - c_lo) * (conc - c_lo) + a_lo)
    return 500


def aqi_name(aqi):
    for limit, name in AQI_NAMES:
        if aqi <= limit:
            return name
    return ''


def uv_category(uv):
    if uv is None:
        return ''
    if uv < 3:
        return 'low'
    if uv < 6:
        return 'moderate'
    if uv < 8:
        return 'high'
    if uv < 11:
        return 'very high'
    return 'extreme'


def circular_spread(angles):
    """Smallest arc (start, end) in degrees, clockwise, containing every angle."""
    angles = sorted(a % 360 for a in angles if a is not None)
    if len(angles) < 2:
        return None
    gaps = [(angles[(i + 1) % len(angles)] - angles[i]) % 360 for i in range(len(angles))]
    i = max(range(len(gaps)), key=lambda k: gaps[k])
    start = angles[(i + 1) % len(angles)]
    end = angles[i]
    width = (end - start) % 360
    if width < 1:
        return None
    return start, end


def moon_path(fullness, waxing, cx=50.0, cy=50.0, r=34.0):
    """SVG path of the lit part of the moon. fullness 0..1.

    Lit limb is a semicircle on the right (waxing) or left (waning) side; the
    terminator is half an ellipse with rx = r*|1 - 2*fullness|.
    """
    f = clamp(fullness, 0.0, 1.0)
    if f <= 0.005:
        return ''
    if f >= 0.995:
        return 'M%g %g A%g %g 0 1 1 %g %g A%g %g 0 1 1 %g %g Z' % (
            cx, cy - r, r, r, cx, cy + r, r, r, cx, cy - r)
    rx = r * abs(1 - 2 * f)
    if waxing:
        limb_sweep, term_sweep = 1, (0 if f < 0.5 else 1)
    else:
        limb_sweep, term_sweep = 0, (1 if f < 0.5 else 0)
    return 'M%g %g A%g %g 0 0 %d %g %g A%.2f %g 0 0 %d %g %g Z' % (
        cx, cy - r, r, r, limb_sweep, cx, cy + r, rx, r, term_sweep, cx, cy - r)


# -----------------------------------------------------------------------------
# The search-list extension
# -----------------------------------------------------------------------------

class Horizon(SearchList):
    """Provides the tag $hz to the Horizon templates."""

    def get_extension_list(self, timespan, db_lookup):
        try:
            model = HorizonModel(self.generator, timespan, db_lookup)
        except Exception as e:  # never let the skin take the report engine down
            log.exception("horizon: could not build data model: %s", e)
            raise
        return [{'hz': model}]


class HorizonModel:
    """Everything the Horizon page shows, in display units."""

    def __init__(self, generator, timespan, db_lookup):
        self.generator = generator
        self.db_lookup = db_lookup
        self.ts = timespan.stop
        self.skin = generator.skin_dict
        self.extras = self.skin.get('Extras', {})
        self.conv = generator.converter
        self.fmtr = generator.formatter
        self.stn = generator.stn_info
        self.hidden = set(option_as_list(self.extras.get('hide', [])) or [])

        self.html_root = os.path.join(generator.config_dict.get('WEEWX_ROOT', ''),
                                      self.skin.get('HTML_ROOT', ''))

        trend_dict = self.skin.get('Units', {}).get('Trend',
                                                    {'time_delta': 10800, 'time_grace': 300})
        self.trend_delta = to_int(trend_dict.get('time_delta', 10800))
        self.tb = weewx.tags.TimeBinder(db_lookup, self.ts,
                                        formatter=self.fmtr, converter=self.conv,
                                        week_start=self.stn.week_start,
                                        rain_year_start=self.stn.rain_year_start,
                                        trend=trend_dict, skin_dict=self.skin)
        self.cur = weewx.tags.RecordBinder(db_lookup, self.ts, self.fmtr, self.conv,
                                           record=generator.record).current()
        self.day = self.tb.day()
        self.dbm = db_lookup(None)
        self.unit_table = self._build_unit_table()

        self.ext = {
            'forecast': self._read_external('forecast', 'forecast.json', 7200),
            'airquality': self._read_external('airquality', 'airquality.json', 7200),
            'quake': self._read_external('quake', 'quake.json', 1800),
            'solar': self._read_external('solar', 'solar.json', 900),
        }

        self.almanac = self._make_almanac()

        # Build each section independently so one failure only blanks one card.
        self.hero = self._safe(self._build_hero, {})
        self.sun = self._safe(self._build_sun, {})
        self.forecast = self._safe(self._build_forecast, {'days': [], 'outlook': ''})
        self.atmosphere = self._safe(self._build_atmosphere, {'rows': []})
        self.wind = self._safe(self._build_wind, {'rows': []})
        self.water = self._safe(self._build_water, {'rows': []})
        self.light = self._safe(self._build_light, {'rows': [], 'pv': []})
        self.air = self._safe(self._build_air, {'rows': [], 'pollen': []})
        self.moon = self._safe(self._build_moon, {})
        self.lightning = self._safe(self._build_lightning_tile, {})
        self.quake = self._safe(self._build_quake, {})
        self.radar = self._safe(self._build_radar, {})
        self.nav = self._safe(self._build_nav, [])
        self.footer = self._safe(self._build_footer, {})
        self.meta = {
            'generated': int(time.time()),
            'record_ts': int(self.ts),
            'archive_interval': self._archive_interval(),
            'refresh': to_int(self.extras.get('refresh_seconds', 60)),
            'tz_offset': self._tz_offset(),
            'version': VERSION,
            'mqtt_ws_url': self.extras.get('mqtt_ws_url', '') or '',
            'mqtt_topic': self.extras.get('mqtt_topic', 'weather/loop'),
            'lat': self.stn.latitude_f,
            'lon': self.stn.longitude_f,
        }

    # ------------------------------------------------------------------ utils

    @staticmethod
    def _safe(fn, default):
        try:
            return fn()
        except Exception as e:
            log.error("horizon: %s failed: %s", fn.__name__, e, exc_info=True)
            return default

    def _q(self, fn):
        """Evaluate a tag expression; any failure becomes None."""
        try:
            v = fn()
            if isinstance(v, weewx.tags.AggTypeBinder):
                v = v._do_query()  # force the aggregate query; returns a ValueHelper
            return v
        except Exception:
            return None

    def _build_unit_table(self):
        table = {}
        fmt_dict = getattr(self.fmtr, 'unit_format_dict', {}) or {}
        for unit, (dec, label) in UNIT_DEFAULTS.items():
            if unit in WEEWX_FORMATTED:
                f = fmt_dict.get(unit)
                if f and '.' in f and f.rstrip().endswith('f'):
                    try:
                        dec = int(f.split('.')[-1].rstrip('f'))
                    except ValueError:
                        pass
                try:
                    lbl = self.fmtr.get_label_string(unit, plural=True)
                    if lbl:
                        label = lbl
                except Exception:
                    pass
            table[unit] = {'d': dec, 'l': label}
        # weewx calls hPa "mbar" internally; show it as hPa.
        table['mbar']['l'] = table['hPa']['l']
        return table

    def item(self, value_t, delta=False):
        """ValueTuple/ValueHelper -> {'v': value in display units, 'u': unit}."""
        if value_t is None:
            return {'v': None, 'u': None}
        if isinstance(value_t, weewx.units.ValueHelper):
            vt = value_t.value_t
        else:
            vt = value_t
        if isinstance(vt, weewx.units.UnknownObsType) or vt is None:
            return {'v': None, 'u': None}
        if vt[2] is not None and vt[1] != self.conv.group_unit_dict.get(vt[2], vt[1]):
            try:
                vt = self.conv.convert(vt)
            except Exception:
                pass
        out = {'v': vt[0], 'u': vt[1]}
        if delta:
            out['d'] = 1
        return out

    def target_unit(self, group):
        return self.conv.group_unit_dict.get(group, weewx.units.USUnits.get(group))

    def convert_to_display(self, value, unit, group):
        if value is None:
            return {'v': None, 'u': None}
        target = self.target_unit(group)
        try:
            v = weewx.units.convert(ValueTuple(value, unit, group), target)[0]
        except Exception:
            return {'v': value, 'u': unit}
        return {'v': v, 'u': target}

    def fmt(self, it, label=True):
        """Format an item {'v','u'} like horizon.js does."""
        if not it or it.get('v') is None:
            return '—'
        u = self.unit_table.get(it.get('u'), {'d': 1, 'l': ''})
        v = it['v']
        if abs(v) >= 1000 and it.get('u') in GROUPED_UNITS:
            s = '{:,.0f}'.format(v)
        elif u['d'] == 0:
            s = '%.0f' % v
        else:
            s = '%.*f' % (u['d'], v)
        if s.startswith('-') and float(s) == 0:
            s = s[1:]
        return s + (u['l'] if label else '')

    def ulabel(self, it):
        if not it or it.get('u') is None:
            return ''
        return self.unit_table.get(it['u'], {'l': ''})['l'].strip()

    def note(self, template, *items):
        """A note with unit-bearing placeholders {0}, {1}, ..."""
        return {'t': template, 'a': list(items)}

    def note_str(self, n):
        if not n:
            return ''
        if isinstance(n, str):
            return n
        try:
            return n['t'].format(*[self.fmt(a) for a in n['a']])
        except (IndexError, KeyError):
            return n.get('t', '')

    def scale(self, key):
        lo, hi, unit = DEFAULT_SCALES[key]
        conf = self.extras.get('scales', {}).get(key)
        if conf:
            parts = option_as_list(conf)
            try:
                lo, hi = float(parts[0]), float(parts[1])
                if len(parts) > 2:
                    unit = parts[2]
            except (ValueError, IndexError):
                log.warning("horizon: bad scale for %s: %s", key, conf)
        return lo, hi, unit

    def row(self, key, label, value, gradient, note=None, group=None, suffix='',
            scale_key=None, delta=False):
        """A scale row. value is a ValueHelper, ValueTuple or an item dict."""
        it = value if isinstance(value, dict) else self.item(value, delta)
        lo, hi, sunit = self.scale(scale_key or key)
        # Express the scale range in the value's unit so the marker math is trivial.
        vunit = it.get('u')
        if vunit and sunit != vunit and group:
            try:
                lo = weewx.units.convert(ValueTuple(lo, sunit, group), vunit)[0]
                hi = weewx.units.convert(ValueTuple(hi, sunit, group), vunit)[0]
            except Exception:
                pass
        elif not vunit and group:
            # Missing value: still show the range in display units.
            t = self.target_unit(group)
            try:
                lo = weewx.units.convert(ValueTuple(lo, sunit, group), t)[0]
                hi = weewx.units.convert(ValueTuple(hi, sunit, group), t)[0]
            except Exception:
                pass
        missing = it.get('v') is None
        if missing:
            note = 'No sensor'
        pct = None
        if not missing and hi != lo:
            pct = round(clamp((it['v'] - lo) / (hi - lo), 0.0, 1.0) * 100, 2)
        r = {
            'id': key, 'k': label, 'val': it, 'min': lo, 'max': hi, 'g': gradient,
            'n': note, 'sfx': suffix, 'pct': pct, 'missing': missing,
        }
        r['vs'] = self.fmt(it, label=False)
        r['us'] = self.ulabel(it)
        r['ns'] = self.note_str(note)
        return r

    def rows(self, *rows):
        return [r for r in rows if r and r['id'] not in self.hidden]

    def _read_external(self, key, default_file, default_age):
        conf = self.extras.get('external', {}).get(key)
        fname, max_age = default_file, default_age
        if conf:
            parts = option_as_list(conf)
            fname = parts[0]
            if len(parts) > 1:
                max_age = to_int(parts[1])
        path = fname if os.path.isabs(fname) else os.path.join(self.html_root, fname)
        try:
            with open(path, encoding='utf-8') as f:
                data = json.load(f)
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as e:
            log.warning("horizon: cannot read %s: %s", path, e)
            return None
        gen = to_float(data.get('generated', 0)) or os.path.getmtime(path)
        if time.time() - gen > max_age:
            log.debug("horizon: %s is stale", path)
            return None
        return data

    def _archive_interval(self):
        try:
            rec = self.dbm.getRecord(self.dbm.lastGoodStamp())
            return int(rec['interval']) * 60
        except Exception:
            return 300

    def _tz_offset(self):
        lt = time.localtime(self.ts)
        return lt.tm_gmtoff if hasattr(lt, 'tm_gmtoff') else -time.timezone

    def _make_almanac(self):
        temp_c, press_mbar = 15.0, 1010.0
        try:
            rec = self.dbm.getRecord(self.ts, max_delta=3600)
            if rec:
                if rec.get('outTemp') is not None:
                    temp_c = weewx.units.convert(
                        weewx.units.as_value_tuple(rec, 'outTemp'), 'degree_C')[0]
                if rec.get('barometer') is not None:
                    press_mbar = weewx.units.convert(
                        weewx.units.as_value_tuple(rec, 'barometer'), 'mbar')[0]
        except Exception:
            pass
        alt_m = weewx.units.convert(self.stn.altitude_vt, 'meter')[0]
        return weewx.almanac.Almanac(self.ts, self.stn.latitude_f, self.stn.longitude_f,
                                     altitude=alt_m, temperature=temp_c,
                                     pressure=press_mbar,
                                     texts=self.skin.get('Almanac', {}),
                                     formatter=self.fmtr, converter=self.conv)

    def _alm(self, fn):
        """Read an almanac attribute that may be a ValueHelper or a float."""
        v = self._q(fn)
        if v is None:
            return None
        return getattr(v, 'raw', v)

    def _last_where(self, sql_where, columns='dateTime'):
        try:
            return self.dbm.getSql(
                'SELECT %s FROM %s WHERE %s AND dateTime <= ? ORDER BY dateTime DESC LIMIT 1'
                % (columns, self.dbm.table_name, sql_where), (self.ts,))
        except Exception:
            return None

    def _db_unit_vt(self, value, obs_type):
        """Wrap a raw database value as a ValueTuple in the database's unit system."""
        unit, group = weewx.units.getStandardUnitType(self.dbm.std_unit_system, obs_type)
        return ValueTuple(value, unit, group)

    def _cur_raw(self, obs, unit):
        """Current value of obs converted to a specific unit, or None."""
        vh = self._q(lambda: getattr(self.cur, obs))
        if vh is None or not vh.has_data():
            return None
        try:
            return vh.convert(unit).raw
        except Exception:
            return None

    # ------------------------------------------------------------------- hero

    def _build_hero(self):
        name = self.extras.get('station_name') or self.stn.location
        lt = time.localtime(self.ts)
        temp = self.item(self._q(lambda: self.cur.outTemp))
        feels = self.item(self._q(lambda: self.cur.appTemp))
        if feels['v'] is None:
            t_f = self._cur_raw('outTemp', 'degree_F')
            key = 'heatindex' if (t_f is not None and t_f >= 80) else 'windchill'
            feels = self.item(self._q(lambda: getattr(self.cur, key)))
        hi = self.item(self._q(lambda: self.day.outTemp.max))
        lo = self.item(self._q(lambda: self.day.outTemp.min))
        hi_t = self._alm(lambda: self.day.outTemp.maxtime)
        lo_t = self._alm(lambda: self.day.outTemp.mintime)

        fc = self.ext['forecast'] or {}
        current = fc.get('current') or {}
        condition = current.get('condition') or ''
        cloud = current.get('cloud_cover')
        outlook = fc.get('outlook') or ''

        alt = self._alm(lambda: self.almanac.sun.alt) if self.almanac.hasExtras else None
        if alt is None:
            # Without pyephem, approximate day/night from sunrise/sunset.
            rise = self._alm(lambda: self.almanac.sunrise)
            sset = self._alm(lambda: self.almanac.sunset)
            if rise and sset:
                alt = 30.0 if rise <= self.ts <= sset else -20.0
        overcast = cloud is not None and cloud >= 87.5

        return {
            'name': name,
            'place': self.extras.get('place', ''),
            'date': '%s %d %s' % (time.strftime('%a', lt), lt.tm_mday, time.strftime('%b', lt)),
            'time': time.strftime('%H:%M', lt),
            'temp': temp, 'temp_s': self.fmt(temp, label=False),
            'feels': feels, 'feels_s': self.fmt(feels, label=False),
            'hi': hi, 'lo': lo, 'hi_s': self.fmt(hi, label=False), 'lo_s': self.fmt(lo, label=False),
            'hi_time': hm(hi_t), 'lo_time': hm(lo_t),
            'deg': '°' if temp.get('u') in ('degree_F', 'degree_C') else '',
            'condition': condition,
            'outlook': outlook,
            'cloud_cover': cloud,
            'sun_alt': None if alt is None else round(alt, 2),
            'phase': sky_phase(alt),
            'sky': sky_colors(alt),
            'overcast': overcast,
        }

    def _build_sun(self):
        a = self.almanac
        rise = self._alm(lambda: a.sunrise)
        sset = self._alm(lambda: a.sunset)
        d = {'sunrise': rise, 'sunset': sset, 'sunrise_s': hm(rise), 'sunset_s': hm(sset),
             'body': None, 'start': None, 'end': None, 'az': None}
        now = self.ts
        if a.hasExtras:
            d['az'] = self._alm(lambda: a.sun.az)
            sun_alt = self._alm(lambda: a.sun.alt)
            if sun_alt is not None and sun_alt > -0.83:
                d.update(body='sun', start=self._alm(lambda: a.sun.previous_rising),
                         end=self._alm(lambda: a.sun.next_setting))
            else:
                moon_alt = self._alm(lambda: a.moon.alt)
                if moon_alt is not None and moon_alt > 0:
                    d.update(body='moon', start=self._alm(lambda: a.moon.previous_rising),
                             end=self._alm(lambda: a.moon.next_setting))
                d['next_sunrise'] = self._alm(lambda: a.sun.next_rising)
        elif rise and sset and rise <= now <= sset:
            d.update(body='sun', start=rise, end=sset)
        d.update(self.arc_geometry(d['start'], d['end'], now))
        d['caption'] = self.sun_caption(d, now)
        return d

    @staticmethod
    def arc_geometry(start, end, now):
        """Position on the 0 0 100 56 arc. Mirrors horizon.js."""
        if not start or not end or end <= start:
            return {'f': None, 'x': None, 'y': None, 'dash': '0 200'}
        f = clamp((now - start) / float(end - start), 0.0, 1.0)
        x = 50 - 44 * math.cos(math.pi * f)
        y = 52 - 44 * math.sin(math.pi * f)
        return {'f': round(f, 4), 'x': round(x, 2), 'y': round(y, 2),
                'dash': '%.2f 200' % (f * 138.2)}

    @staticmethod
    def sun_caption(d, now):
        if d['body'] == 'sun':
            return ['sunrise ' + hm(d['start']),
                    duration(d['end'] - now) + ' of light left',
                    'sunset ' + hm(d['end'])]
        if d['body'] == 'moon':
            return ['moonrise ' + hm(d['start']),
                    'sunrise ' + hm(d.get('next_sunrise')),
                    'moonset ' + hm(d['end'])]
        nxt = d.get('next_sunrise') or (d['sunrise'] if d['sunrise'] and d['sunrise'] > now else None)
        return ['sunset ' + d['sunset_s'],
                ('sunrise in ' + duration(nxt - now)) if nxt else 'night',
                'sunrise ' + (hm(nxt) if nxt else d['sunrise_s'])]

    def _build_forecast(self):
        fc = self.ext['forecast']
        if not fc:
            return {'days': [], 'outlook': '', 'available': False}
        tunit = (fc.get('units') or {}).get('temperature', 'degree_C')
        days = []
        for i, day in enumerate((fc.get('days') or [])[:5]):
            lo = self.convert_to_display(day.get('lo'), tunit, 'group_temperature')
            hi = self.convert_to_display(day.get('hi'), tunit, 'group_temperature')
            try:
                dt = datetime.date.fromisoformat(day['date'])
                label = 'Today' if i == 0 else dt.strftime('%a')
            except (KeyError, ValueError):
                label = day.get('label', '')
            days.append({'d': label, 'lo': lo, 'hi': hi, 'cond': day.get('condition', ''),
                         'code': day.get('code'), 'pop': day.get('pop')})
        vals = [x[k]['v'] for x in days for k in ('lo', 'hi') if x[k]['v'] is not None]
        lo_all, hi_all = (min(vals), max(vals)) if vals else (0, 1)
        span = (hi_all - lo_all) or 1
        for x in days:
            if x['lo']['v'] is None or x['hi']['v'] is None:
                x['left'], x['width'] = 0, 0
            else:
                x['left'] = round((x['lo']['v'] - lo_all) / span * 100, 1)
                x['width'] = round(max(2.0, (x['hi']['v'] - x['lo']['v']) / span * 100), 1)
            x['lo_s'] = self.fmt(x['lo'], label=False)
            x['hi_s'] = self.fmt(x['hi'], label=False)
        return {'days': days, 'outlook': fc.get('outlook', ''), 'available': True}

    # ------------------------------------------------------------- atmosphere

    def _build_atmosphere(self):
        temp_r = self.row('outTemp', 'Temperature', self._q(lambda: self.cur.outTemp),
                          GRADIENTS['temp'], group='group_temperature',
                          note=self.note('range today {0} – {1}',
                                         self.item(self._q(lambda: self.day.outTemp.min)),
                                         self.item(self._q(lambda: self.day.outTemp.max))))

        t = self.item(self._q(lambda: self.cur.outTemp))
        dp = self.item(self._q(lambda: self.cur.dewpoint))
        spread = {'v': None, 'u': None}
        if t['v'] is not None and dp['v'] is not None:
            spread = {'v': t['v'] - dp['v'], 'u': t['u'], 'd': 1}
        dew_r = self.row('dewpoint', 'Dew point', dp, GRADIENTS['temp'],
                         group='group_temperature', note=self.note('spread {0}', spread))

        hum_r = self.row('outHumidity', 'Humidity', self._q(lambda: self.cur.outHumidity),
                         GRADIENTS['humidity'], group='group_percent',
                         note=self.note('min {0} · max {1} today',
                                        self.item(self._q(lambda: self.day.outHumidity.min)),
                                        self.item(self._q(lambda: self.day.outHumidity.max))))

        # Pressure trend
        trend = self._q(lambda: self.tb.trend().barometer)
        bar_note = 'trend unavailable'
        if trend is not None and trend.has_data():
            tr = self.item(trend)
            hpa = trend.convert('mbar').raw
            hours = self.trend_delta / 3600.0
            if abs(hpa) < 0.5:
                word = 'steady'
            elif abs(hpa) >= 3.5:
                word = 'rising quickly' if hpa > 0 else 'falling quickly'
            else:
                word = 'rising' if hpa > 0 else 'falling'
            tr['v'] = abs(tr['v'])
            bar_note = self.note('%s {0} / %g h' % (word, hours), tr)
        bar_r = self.row('barometer', 'Pressure', self._q(lambda: self.cur.barometer),
                         GRADIENTS['pressure'], group='group_pressure', note=bar_note)

        cloud = ((self.ext['forecast'] or {}).get('current') or {}).get('cloud_cover')
        if cloud is not None:
            oktas = int(round(cloud / 12.5))
            words = ['clear', 'few', 'few', 'scattered', 'scattered', 'broken', 'broken',
                     'broken', 'overcast'][oktas]
            cb_note = 'cover %d/8 oktas · %s' % (oktas, words)
        else:
            cb_note = 'estimated from temperature and dew point'
        cb_r = self.row('cloudbase', 'Cloud base', self._q(lambda: self.cur.cloudbase),
                        GRADIENTS['cloudbase'], group='group_altitude', note=cb_note)
        return {'rows': self.rows(temp_r, dew_r, hum_r, bar_r, cb_r)}

    # ------------------------------------------------------------------- wind

    def _build_wind(self):
        speed = self.item(self._q(lambda: self.cur.windSpeed))
        wdir = self._alm(lambda: self.cur.windDir)
        ms = self._cur_raw('windSpeed', 'meter_per_second')
        bft = None
        if ms is not None:
            bft = next(i for i, (lim, _) in enumerate(BEAUFORT) if ms < lim)

        minutes = to_int(self.extras.get('wind_spread_minutes', 10))
        spread = None
        try:
            rows = self.dbm.genSql(
                'SELECT windDir, windGustDir FROM %s WHERE dateTime > ? AND dateTime <= ?'
                % self.dbm.table_name, (self.ts - minutes * 60, self.ts))
            angles = [a for r in rows for a in r if a is not None]
            if wdir is not None:
                angles.append(wdir)
            spread = circular_spread(angles)
        except Exception:
            pass

        gust_max = self._q(lambda: self.day.windGust.max)
        gust_t = self._alm(lambda: self.day.windGust.maxtime)
        run = self.item(self._q(lambda: self.day.windrun.sum))
        gust_note = self.note('max {0} at %s · run {1}' % hm(gust_t), self.item(gust_max), run)
        gust_r = self.row('windGust', 'Gust', self._q(lambda: self.cur.windGust),
                          GRADIENTS['gust'], group='group_speed', note=gust_note)

        # Air density from station pressure, temperature and humidity.
        rho = None
        t_c = self._cur_raw('outTemp', 'degree_C')
        p_hpa = self._cur_raw('pressure', 'mbar')
        rh = self._cur_raw('outHumidity', 'percent')
        if t_c is not None and p_hpa is not None:
            pv = svp_kpa(t_c) * 1000 * ((rh or 0) / 100.0)
            pd = p_hpa * 100 - pv
            tk = t_c + 273.15
            rho = pd / (287.058 * tk) + pv / (461.495 * tk)
        dens_r = self.row('air_density', 'Air density',
                          {'v': rho, 'u': 'kg_per_meter_cubed' if rho else None},
                          GRADIENTS['density'],
                          note='from station pressure, temperature and humidity')

        return {
            'speed': speed, 'speed_s': self.fmt(speed, label=False),
            'speed_u': self.ulabel(speed),
            'dir': None if wdir is None else round(wdir),
            'ordinal': '' if wdir is None else ORDINALS[int((wdir % 360) / 22.5 + 0.5) % 16],
            'beaufort': bft, 'beaufort_name': BEAUFORT[bft][1] if bft is not None else '',
            'spread': None if not spread else [round(spread[0]), round(spread[1])],
            'spread_path': self.sector_path(spread),
            'spread_minutes': minutes,
            'rows': self.rows(gust_r, dens_r),
        }

    @staticmethod
    def sector_path(spread):
        """Wedge from the compass centre covering the direction spread."""
        if not spread:
            return ''
        a0, a1 = spread
        width = (a1 - a0) % 360
        r = 36
        x0 = 50 + r * math.sin(math.radians(a0))
        y0 = 50 - r * math.cos(math.radians(a0))
        x1 = 50 + r * math.sin(math.radians(a1))
        y1 = 50 - r * math.cos(math.radians(a1))
        large = 1 if width > 180 else 0
        return 'M50 50 L%.2f %.2f A%d %d 0 %d 1 %.2f %.2f Z' % (x0, y0, r, r, large, x1, y1)

    # ------------------------------------------------------------------ water

    def _build_water(self):
        month = self.tb.month()
        year = self.tb.year()
        last24 = self.tb.span(hour_delta=24)
        rain_r = self.row('rain', 'Rain today', self._q(lambda: self.day.rain.sum),
                          GRADIENTS['rain'], group='group_rain',
                          note=self.note('24 h {0} · month {1} · year {2}',
                                         self.item(self._q(lambda: last24.rain.sum)),
                                         self.item(self._q(lambda: month.rain.sum)),
                                         self.item(self._q(lambda: year.rain.sum))))

        last = self._last_where('rain > 0')
        if last:
            day_ts = weewx.tags.TimeBinder(self.db_lookup, last[0], formatter=self.fmtr,
                                           converter=self.conv).day()
            total = self.item(self._q(lambda: day_ts.rain.sum))
            rr_note = self.note('last rain %s %s · {0} that day' % (dmon(last[0]), hm(last[0])),
                                total)
        else:
            rr_note = 'no rain recorded'
        rr_r = self.row('rainRate', 'Rain rate', self._q(lambda: self.cur.rainRate),
                        GRADIENTS['rain'], group='group_rainrate', note=rr_note)

        hour = self.tb.span(hour_delta=1)
        et_r = self.row('ET', 'Evapotranspiration', self._q(lambda: self.day.ET.sum),
                        GRADIENTS['et'], group='group_rain',
                        note=self.note('last hour {0}', self.item(self._q(lambda: hour.ET.sum))))

        t_c = self._cur_raw('outTemp', 'degree_C')
        rh = self._cur_raw('outHumidity', 'percent')
        vpd = None
        if t_c is not None and rh is not None:
            vpd = svp_kpa(t_c) * (1 - rh / 100.0)
        if vpd is None:
            vnote = None
        elif vpd < 0.4:
            vnote = 'low · ideal 0.4–0.8 kPa'
        elif vpd <= 0.8:
            vnote = 'ideal (0.4–0.8 kPa)'
        else:
            vnote = 'high · ideal 0.4–0.8 kPa'
        vpd_r = self.row('vpd', 'Vapour pressure deficit',
                         {'v': vpd, 'u': 'kPa' if vpd is not None else None},
                         GRADIENTS['vpd'], note=vnote)

        lt = self._lightning_info()
        light_r = self.row('lightning', 'Lightning strikes', lt['count'],
                           GRADIENTS['lightning'], note=lt['note'])
        return {'rows': self.rows(rain_r, rr_r, et_r, vpd_r, light_r)}

    def _lightning_info(self):
        if not hasattr(self, '_lt'):
            count = self._q(lambda: self.day.lightning_strike_count.sum)
            it = self.item(count)
            if it['v'] is not None:
                it['u'] = 'count'
            last = self._last_where('lightning_strike_count > 0', 'dateTime, lightning_distance')
            if last:
                dist = self.item(self._db_unit_vt(last[1], 'lightning_distance'))
                note = self.note('last %s, {0}' % dmon(last[0]), dist)
                short = self.note('today · last %s, {0}' % dmon(last[0]), dist)
            elif it['v'] is not None:
                note = short = 'no strikes recorded'
            else:
                note = short = None
            self._lt = {'count': it, 'note': note, 'short': short}
        return self._lt

    # ------------------------------------------------------------------ light

    def _build_light(self):
        rad = self._q(lambda: self.cur.radiation)
        rad_r = self.row('radiation', 'Solar radiation', rad, GRADIENTS['radiation'],
                         group='group_radiation',
                         note=self.note('max {0} at %s'
                                        % hm(self._alm(lambda: self.day.radiation.maxtime)),
                                        self.item(self._q(lambda: self.day.radiation.max))))

        uv_it = self.item(self._q(lambda: self.cur.UV))
        uv_r = self.row('UV', 'UV index', uv_it, GRADIENTS['uv'], group='group_uv',
                        suffix=uv_category(uv_it['v']),
                        note=self.note('max {0} at %s'
                                       % hm(self._alm(lambda: self.day.UV.maxtime)),
                                       self.item(self._q(lambda: self.day.UV.max))))

        lux = self.item(self._q(lambda: self.cur.illuminance))
        lux_note = None
        if lux['v'] is None:
            rad_it = self.item(rad)
            if rad_it['v'] is not None:
                wm2 = self._cur_raw('radiation', 'watt_per_meter_squared')
                lux = {'v': wm2 * 126.7, 'u': 'lux'}
                lux_note = 'estimated from radiation'
        sun_dur = self._q(lambda: self.day.sunshineDur.sum)
        if sun_dur is not None and sun_dur.has_data():
            secs = sun_dur.convert('second').raw
            lux_note = 'sunshine %s today' % duration(secs)
        lux_r = self.row('illuminance', 'Illuminance', lux, GRADIENTS['lux'],
                         group='group_illuminance', note=lux_note or '')

        pv = []
        sol = self.ext['solar']
        if sol:
            bkw = sol.get('battery_kw')
            arrow = '' if not bkw else ('↑' if bkw > 0 else '↓')
            pv = [
                {'k': 'PV', 'v': {'v': sol.get('pv_kw'), 'u': 'kilowatt'}, 'accent': True},
                {'k': 'Battery', 'v': {'v': sol.get('battery_pct'), 'u': 'percent'},
                 'arrow': arrow},
                {'k': 'Grid', 'v': {'v': sol.get('grid_kw'), 'u': 'kilowatt'}},
            ]
            for p in pv:
                p['s'] = self.fmt(p['v']) + ((' ' + p['arrow']) if p.get('arrow') else '')
        return {'rows': self.rows(rad_r, uv_r, lux_r), 'pv': pv}

    # -------------------------------------------------------------------- air

    def _build_air(self):
        aq = self.ext['airquality'] or {}
        model = aq.get('current') or {}
        source = aq.get('source', 'model')

        def value(obs):
            vh = self._q(lambda: getattr(self.cur, obs))
            if vh is not None and vh.has_data():
                return vh.raw, 'station'
            if model.get(obs) is not None:
                return float(model[obs]), source
            return None, None

        def air_row(obs, label, note_extra=''):
            v, src = value(obs)
            g = WHO_GUIDELINE[obs]
            it = {'v': v, 'u': 'microgram_per_meter_cubed' if v is not None else None}
            if v is not None:
                n = '%d%% of WHO guideline · %s' % (round(v / g * 100), src)
                if note_extra:
                    n = note_extra + ' · ' + n
            else:
                n = None
            r = self.row(obs, label, it, GRADIENTS['air'], note=n, scale_key='aod')
            # WHO scale: 0 .. guideline
            r['min'], r['max'] = 0, g
            r['pct'] = None if v is None else round(clamp(v / g, 0, 1) * 100, 2)
            return r

        co, _ = value('co')
        nh3, _ = value('nh3')
        so2_r = air_row('so2', 'SO₂ · CO')
        if co is not None and not so2_r['missing']:
            so2_r['n'] = self.note('CO {0} · ' + so2_r['ns'],
                                   {'v': co, 'u': 'microgram_per_meter_cubed'})
            so2_r['ns'] = self.note_str(so2_r['n'])

        aod = model.get('aod')
        aod_r = self.row('aod', 'Aerosol optical depth',
                         {'v': aod, 'u': 'unitless' if aod is not None else None},
                         GRADIENTS['aod'],
                         note=(self.note('NH₃ {0}', {'v': nh3, 'u': 'microgram_per_meter_cubed'})
                               if nh3 is not None else ('' if aod is not None else None)))

        rows = self.rows(air_row('o3', 'Ozone'), air_row('no2', 'Nitrogen dioxide'),
                         so2_r, air_row('pm2_5', 'PM2.5'), aod_r)

        # AQI header: station PM sensor first, then the model's US AQI.
        pm25 = self._cur_raw('pm2_5', 'microgram_per_meter_cubed')
        pm10 = self._cur_raw('pm10_0', 'microgram_per_meter_cubed')
        if pm25 is not None or pm10 is not None:
            aqi = max(a for a in (epa_aqi(pm25, AQI_PM25), epa_aqi(pm10, AQI_PM10))
                      if a is not None)
            header = 'US AQI %d · %s' % (aqi, aqi_name(aqi))
        elif model.get('us_aqi') is not None:
            aqi = int(model['us_aqi'])
            header = 'US AQI %d · %s · model' % (aqi, aqi_name(aqi))
        else:
            header = 'AQI — no PM sensor'

        pollen = []
        for key, label in (('grass', 'Grass'), ('tree', 'Tree'), ('weed', 'Weed')):
            p = (aq.get('pollen') or {}).get(key) or {}
            pollen.append({'k': label, 'v': p.get('level') or '—'})
        return {'rows': rows, 'header': header, 'pollen': pollen}

    # ------------------------------------------------------------- moon, etc.

    def _build_moon(self):
        a = self.almanac
        fullness = self._q(lambda: a.moon_fullness)
        phase = self._q(lambda: a.moon_phase) or ''
        nfull = self._alm(lambda: a.next_full_moon)
        nnew = self._alm(lambda: a.next_new_moon)
        waxing = bool(nfull and nnew and nfull < nnew)
        if not a.hasExtras:
            idx = self._q(lambda: a.moon_index)
            waxing = idx is not None and 0 < idx < 4
        rise = self._alm(lambda: a.moon.next_rising) if a.hasExtras else None
        mset = self._alm(lambda: a.moon.next_setting) if a.hasExtras else None
        events = []
        if rise or mset:
            first = sorted([(t, n) for t, n in ((rise, 'rise'), (mset, 'set')) if t])[0]
            events.append('%s %s' % (first[1], hm(first[0])))
        if nfull:
            events.append('full ' + dmon(nfull))
        if nnew:
            events.append('new ' + dmon(nnew))
        f = (fullness or 0) / 100.0
        return {
            'phase': phase[:1].upper() + phase[1:],
            'fullness': fullness,
            'waxing': waxing,
            'path': moon_path(f, waxing),
            'line': ' · '.join(events),
        }

    def _build_lightning_tile(self):
        lt = self._lightning_info()
        return {'count': lt['count'], 'count_s': self.fmt(lt['count'], label=False),
                'n': lt['short'], 'ns': self.note_str(lt['short']) or 'No sensor'}

    def _build_quake(self):
        q = (self.ext['quake'] or {}).get('quake')
        if not q:
            return {'available': False}
        dist = self.convert_to_display(q.get('distance_km'), 'km', 'group_distance')
        depth = self.convert_to_display(q.get('depth_km'), 'km', 'group_distance')
        when = q.get('time')
        n = self.note('{0} · depth {1}', dist, depth)
        n2 = '%s UTC' % (time.strftime('%d %b %H:%M', time.gmtime(when)) if when else '—')
        return {'available': True,
                'mag': 'M%.1f' % q['mag'] if q.get('mag') is not None else '—',
                'place': q.get('place', ''),
                'n': n, 'ns': self.note_str(n), 'n2': n2, 'n2s': n2,
                'url': q.get('url', '')}

    def _build_radar(self):
        url = self.extras.get('radar_url',
                              'https://embed.windy.com/embed.html?type=map&location=coordinates'
                              '&metricRain=default&metricTemp=default&metricWind=default'
                              '&zoom=7&overlay=radar&product=radar&level=surface'
                              '&lat={lat}&lon={lon}')
        if not url or not to_bool(self.extras.get('show_radar', True)):
            return {'url': ''}
        return {'url': url.replace('{lat}', '%.3f' % self.stn.latitude_f)
                          .replace('{lon}', '%.3f' % self.stn.longitude_f)}

    def _build_nav(self):
        nav = self.extras.get('nav', {})
        return [{'label': k, 'url': v} for k, v in nav.items()]

    def _build_footer(self):
        up = None
        launch = getattr(weewx, 'launchtime_ts', None)
        if launch:
            secs = int(time.time() - launch)
            d, rem = divmod(secs, 86400)
            h, rem = divmod(rem, 3600)
            up = 'up %dd %02dh %02dm' % (d, h, rem // 60)
        return {'version': 'weewx %s' % weewx.__version__, 'uptime': up or ''}

    # ------------------------------------------------------------------- JSON

    def as_dict(self):
        return {
            'meta': self.meta, 'units': self.unit_table,
            'hero': self.hero, 'sun': self.sun, 'forecast': self.forecast,
            'atmosphere': self.atmosphere, 'wind': self.wind, 'water': self.water,
            'light': self.light, 'air': self.air, 'moon': self.moon,
            'lightning': self.lightning, 'quake': self.quake,
        }

    @property
    def json(self):
        def default(o):
            if isinstance(o, float) and (math.isnan(o) or math.isinf(o)):
                return None
            return str(o)
        return json.dumps(self.as_dict(), default=default, ensure_ascii=False,
                          separators=(',', ':'))

    @property
    def json_attr(self):
        """JSON safe to embed inside <script type="application/json">."""
        return self.json.replace('</', '<\\/')

    @staticmethod
    def e(s):
        """HTML-escape for templates."""
        return html.escape('' if s is None else str(s), quote=True)

    def asset(self, name):
        """URL for a static file with a content hash, so browsers never run a stale copy."""
        try:
            path = os.path.join(self.generator.config_dict.get('WEEWX_ROOT', ''),
                                self.skin.get('SKIN_ROOT', 'skins'), self.skin.get('skin', ''), name)
            with open(path, 'rb') as f:
                tag = hashlib.md5(f.read()).hexdigest()[:10]
        except OSError:
            tag = VERSION
        return '%s?v=%s' % (name, tag)

    def temp_html(self, s):
        """Hero temperature with the decimal point wrapped so CSS can give it room."""
        return self.e(s).replace('.', '<span class="dp">.</span>', 1)

    def pct_style(self, r):
        return 'display:none' if r.get('pct') is None else 'left:%s%%' % r['pct']
