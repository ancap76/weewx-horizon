/* Horizon skin for weewx — live updates.
 *
 * The page is fully rendered by the server. This script:
 *   - polls data.json and patches values, markers, compass and moon in place
 *   - moves the sun (or moon) along the arc and ticks the clock between polls
 *   - converts units client-side (°F/°C, mph/km/h, inHg/hPa, in/mm), remembered per browser
 *   - flags stale data
 *   - optionally listens to weewx-mqtt loop packets over websockets
 *   - lets visitors drag tiles to rearrange them (saved per browser)
 * No dependencies.
 */
(function () {
  "use strict";

  var STORE_KEY = "horizon.units";
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  var f = function (name) { return $('[data-f="' + name + '"]'); };

  // ------------------------------------------------------------------ units

  // family -> unit -> factor to the family's base unit (temperature handled separately)
  var FACTORS = {
    speed: { meter_per_second: 1, mile_per_hour: 0.44704, km_per_hour: 1 / 3.6, knot: 0.514444 },
    press: { mbar: 1, hPa: 1, inHg: 33.8639, mmHg: 1.33322 },
    rain: { mm: 1, cm: 10, inch: 25.4 },
    rate: { mm_per_hour: 1, cm_per_hour: 10, inch_per_hour: 25.4 },
    alt: { meter: 1, foot: 0.3048 },
    dist: { km: 1, mile: 1.609344 }
  };
  var FAMILY = { degree_F: "temp", degree_C: "temp" };
  Object.keys(FACTORS).forEach(function (fam) {
    Object.keys(FACTORS[fam]).forEach(function (u) { FAMILY[u] = fam; });
  });

  var prefs = loadPrefs();

  function loadPrefs() {
    try { return JSON.parse(localStorage.getItem(STORE_KEY)) || {}; } catch (e) { return {}; }
  }
  function savePrefs() {
    try { localStorage.setItem(STORE_KEY, JSON.stringify(prefs)); } catch (e) { /* private mode */ }
  }

  function targetUnit(u) {
    switch (FAMILY[u]) {
      case "temp": return prefs.temp || u;
      case "speed": return prefs.wind || u;
      case "dist": return prefs.wind ? (prefs.wind === "km_per_hour" ? "km" : "mile") : u;
      case "press": return prefs.pressure || u;
      case "rain": return prefs.rain || u;
      case "rate": return prefs.rain ? (prefs.rain === "mm" ? "mm_per_hour" : "inch_per_hour") : u;
      case "alt": return prefs.rain ? (prefs.rain === "mm" ? "meter" : "foot") : u;
      default: return u;
    }
  }

  function convertValue(v, from, to, delta) {
    if (v === null || v === undefined || from === to || !from || !to) return v;
    var fam = FAMILY[from];
    if (fam !== FAMILY[to]) return v;
    if (fam === "temp") {
      if (delta) return from === "degree_F" ? v * 5 / 9 : v * 9 / 5;
      return from === "degree_F" ? (v - 32) * 5 / 9 : v * 9 / 5 + 32;
    }
    return v * FACTORS[fam][from] / FACTORS[fam][to];
  }

  // item {v, u, d?} -> item in the visitor's preferred unit
  function conv(it) {
    if (!it || it.v === null || it.v === undefined || !it.u) return it || { v: null, u: null };
    var to = targetUnit(it.u);
    return { v: convertValue(it.v, it.u, to, it.d), u: to, d: it.d };
  }

  var GROUPED = { foot: 1, meter: 1, mile: 1, km: 1, lux: 1 };

  function fmt(it, withLabel) {
    if (!it || it.v === null || it.v === undefined) return "—";
    var spec = (state.units && state.units[it.u]) || { d: 1, l: "" };
    var s;
    if (Math.abs(it.v) >= 1000 && GROUPED[it.u]) {
      s = Math.round(it.v).toLocaleString("en-US");
    } else {
      s = Number(it.v).toFixed(spec.d);
    }
    if (/^-0(\.0+)?$/.test(s)) s = s.slice(1);
    return withLabel === false ? s : s + spec.l;
  }
  function ulabel(it) {
    if (!it || !it.u) return "";
    return ((state.units && state.units[it.u]) || { l: "" }).l.trim();
  }

  function noteText(n) {
    if (!n) return "";
    if (typeof n === "string") return n;
    return n.t.replace(/\{(\d+)\}/g, function (_, i) { return fmt(conv(n.a[+i])); });
  }

  // --------------------------------------------------------------- helpers

  function setText(el, text) { if (el && el.textContent !== text) el.textContent = text; }
  function esc(s) {
    return String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function stationDate(ts) { return new Date((ts + state.data.meta.tz_offset) * 1000); }
  function hm(ts) {
    if (!ts) return "—";
    var d = stationDate(ts);
    return pad(d.getUTCHours()) + ":" + pad(d.getUTCMinutes());
  }
  function duration(sec) {
    sec = Math.max(0, Math.floor(sec));
    var m = Math.floor(sec / 60), h = Math.floor(m / 60);
    m = m % 60;
    return h ? h + " h " + pad(m) + " m" : m + " m";
  }
  function now() { return Date.now() / 1000; }

  // ---------------------------------------------------------------- render

  var state = { data: null, units: null, lastOk: 0 };

  function renderRow(r) {
    var el = $('[data-row="' + r.id + '"]');
    if (!el) return;
    var it = conv(r.val);
    var missing = it.v === null || it.v === undefined;
    el.classList.toggle("is-missing", missing);
    setText($(".v", el), fmt(it, false));
    setText($(".u", el), ulabel(it));
    var sfx = $(".sfx", el);
    if (sfx) setText(sfx, r.sfx || "");
    setText($(".note", el), missing ? "No sensor" : noteText(r.n));

    var unit = r.val && r.val.u;
    var lo = unit ? convertValue(r.min, unit, it.u) : r.min;
    var hi = unit ? convertValue(r.max, unit, it.u) : r.max;
    var bar = $(".bar", el), marker = $(".marker", el);
    if (missing || hi === lo) {
      marker.style.display = "none";
      bar.removeAttribute("aria-valuenow");
    } else {
      var pct = Math.max(0, Math.min(1, (it.v - lo) / (hi - lo))) * 100;
      marker.style.display = "";
      marker.style.left = pct.toFixed(2) + "%";
      bar.setAttribute("aria-valuenow", +it.v.toFixed(3));
      bar.setAttribute("aria-valuetext", fmt(it));
    }
    bar.setAttribute("aria-valuemin", +(+lo).toFixed(3));
    bar.setAttribute("aria-valuemax", +(+hi).toFixed(3));
  }

  function renderHero(d) {
    var h = d.hero || {};
    var temp = conv(h.temp);
    var deg = temp && (temp.u === "degree_F" || temp.u === "degree_C") ? "°" : "";
    var tempEl = f("temp"), tempHtml = esc(fmt(temp, false)).replace(".", '<span class="dp">.</span>');
    if (tempEl && tempEl.innerHTML !== tempHtml) tempEl.innerHTML = tempHtml;
    setText(f("feels"), fmt(conv(h.feels), false));
    setText(f("hi"), fmt(conv(h.hi), false));
    setText(f("lo"), fmt(conv(h.lo), false));
    setText(f("condition"), h.condition || "Now");
    var outlook = (d.forecast && d.forecast.outlook) || "";
    var wrap = f("outlook-wrap");
    if (wrap) wrap.innerHTML = outlook ? ' · <span data-f="outlook">' + esc(outlook) + "</span>" : "";
    document.title = (h.name || "Weather") + " · " + fmt(temp, false) + deg;

    var hero = $(".hero");
    if (h.sky && hero) {
      hero.style.setProperty("--sky-1", h.sky[0]);
      hero.style.setProperty("--sky-2", h.sky[1]);
      hero.style.setProperty("--sky-3", h.sky[2]);
      hero.classList.toggle("is-overcast", !!h.overcast);
    }
    document.body.className = "phase-" + (h.phase || "day");
  }

  function renderForecast(d) {
    var box = f("forecast");
    if (!box) return;
    var days = (d.forecast && d.forecast.days) || [];
    if (!days.length) { box.innerHTML = '<p class="empty">No forecast data</p>'; return; }
    box.innerHTML = days.map(function (x) {
      return '<div class="fc-row" title="' + esc(x.cond) + '"><span class="fc-day">' + esc(x.d) +
        '</span><span class="fc-lo">' + fmt(conv(x.lo), false) + '°</span>' +
        '<div class="fc-bar"><div class="fc-fill" style="left:' + x.left + "%;width:" + x.width +
        '%"></div></div><span class="fc-hi">' + fmt(conv(x.hi), false) + "°</span></div>";
    }).join("");
  }

  function renderWind(w) {
    if (!w) return;
    var sp = conv(w.speed);
    setText(f("wind-speed"), fmt(sp, false));
    setText(f("wind-unit"), ulabel(sp));
    setText(f("wind-dir"), w.dir === null || w.dir === undefined ? "calm" : w.ordinal + " " + w.dir + "°");
    setText(f("beaufort"), w.beaufort === null || w.beaufort === undefined ? "Beaufort —"
      : "Beaufort " + w.beaufort + " · " + w.beaufort_name);
    var needle = f("needle");
    if (needle) {
      needle.style.transform = "rotate(" + (w.dir || 0) + "deg)";
      needle.style.opacity = w.dir === null || w.dir === undefined ? "0" : "";
    }
    var spread = f("spread");
    if (spread) spread.setAttribute("d", w.spread_path || "");
    setText(f("compass-title"), "Wind " + fmt(sp) + " from " + (w.ordinal || "—") + " " + (w.dir === null ? "" : w.dir + "°"));
  }

  function renderStack(d) {
    var m = d.moon || {};
    var mp = f("moon-path");
    if (mp) mp.setAttribute("d", m.path || "");
    setText(f("moon-phase"), (m.phase || "—") + " · " + (m.fullness === null || m.fullness === undefined ? "—" : m.fullness) + "%");
    setText(f("moon-line"), m.line || "");

    var l = d.lightning || {};
    setText(f("lightning-count"), fmt(l.count, false));
    setText(f("lightning-note"), noteText(l.n) || "No sensor");

    var q = d.quake || {};
    setText(f("quake-mag"), q.available ? q.mag : "—");
    setText(f("quake-place"), q.available ? q.place : "No data");
    setText(f("quake-note"), q.available ? noteText(q.n) : "");
    setText(f("quake-note2"), q.available ? q.n2 : "");

    var pv = (d.light && d.light.pv) || [];
    var tiles = f("pv");
    if (tiles) {
      tiles.hidden = !pv.length;
      tiles.innerHTML = pv.map(function (p) {
        return '<div class="tile' + (p.accent ? " accent" : "") + '"><span class="tile-k">' + esc(p.k) +
          '</span><span class="tile-v">' + esc(fmt(p.v) + (p.arrow ? " " + p.arrow : "")) + "</span></div>";
      }).join("");
    }

    var air = d.air || {};
    setText(f("aqi"), air.header || "");
    var pills = f("pollen");
    if (pills) {
      pills.innerHTML = (air.pollen || []).map(function (p) {
        return '<span class="pill">' + esc(p.k) + " · " + esc(p.v) + "</span>";
      }).join("");
    }
  }

  function render() {
    var d = state.data;
    if (!d) return;
    state.units = d.units;
    renderHero(d);
    renderForecast(d);
    ["atmosphere", "wind", "water", "light", "air"].forEach(function (g) {
      ((d[g] && d[g].rows) || []).forEach(renderRow);
    });
    renderWind(d.wind);
    renderStack(d);
    syncUnitButtons();
    tick();
  }

  // -------------------------------------------------- clock, arc, staleness

  function tick() {
    var d = state.data;
    if (!d) return;
    var t = now();

    var sd = stationDate(t);
    var days = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
    var months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    setText(f("clock"), pad(sd.getUTCHours()) + ":" + pad(sd.getUTCMinutes()));
    setText(f("date"), days[sd.getUTCDay()] + " " + sd.getUTCDate() + " " + months[sd.getUTCMonth()]);

    // Sun or moon on the arc
    var s = d.sun || {};
    var body = f("arc-body"), done = f("arc-done");
    var visible = s.body && s.start && s.end && t >= s.start - 60 && t <= s.end + 60;
    if (visible) {
      var frac = Math.max(0, Math.min(1, (t - s.start) / (s.end - s.start)));
      var x = 50 - 44 * Math.cos(Math.PI * frac), y = 52 - 44 * Math.sin(Math.PI * frac);
      $$("circle", body).forEach(function (c) { c.setAttribute("cx", x.toFixed(2)); c.setAttribute("cy", y.toFixed(2)); });
      body.style.display = "";
      done.style.strokeDasharray = (frac * 138.2).toFixed(2) + " 200";
      if (s.body === "sun") {
        setText(f("cap0"), "sunrise " + hm(s.start));
        setText(f("cap1"), duration(s.end - t) + " of light left");
        setText(f("cap2"), "sunset " + hm(s.end));
      } else {
        setText(f("cap0"), "moonrise " + hm(s.start));
        setText(f("cap1"), s.next_sunrise ? "sunrise " + hm(s.next_sunrise) : "");
        setText(f("cap2"), "moonset " + hm(s.end));
      }
    } else if (body) {
      body.style.display = "none";
      done.style.strokeDasharray = "0 200";
      if (s.next_sunrise && t < s.next_sunrise) {
        setText(f("cap1"), "sunrise in " + duration(s.next_sunrise - t));
      }
    }

    // Stale chips: station data older than 3 archive intervals
    var age = t - d.meta.record_ts;
    var stale = age > 3 * (d.meta.archive_interval || 300);
    $$(".card .stale").forEach(function (el) { el.hidden = !stale; el.title = "last update " + duration(age) + " ago"; });
  }

  // ----------------------------------------------------------- unit toggle

  function defaultUnit(sys) {
    var d = state.data || {};
    var row = function (g, id) {
      var r = ((d[g] && d[g].rows) || []).filter(function (x) { return x.id === id; })[0];
      return r && r.val && r.val.u;
    };
    switch (sys) {
      case "temp": return d.hero && d.hero.temp && d.hero.temp.u;
      case "wind": return (d.wind && d.wind.speed && d.wind.speed.u) || row("wind", "windGust");
      case "pressure": return row("atmosphere", "barometer");
      case "rain": return row("water", "rain");
    }
  }

  function syncUnitButtons() {
    var bar = f("units");
    if (!bar) return;
    bar.hidden = false;
    $$(".seg", bar).forEach(function (seg) {
      var sys = seg.getAttribute("data-sys");
      var active = prefs[sys] || defaultUnit(sys);
      if (active === "hPa") active = "mbar";
      $$("button", seg).forEach(function (b) {
        b.setAttribute("aria-pressed", b.getAttribute("data-val") === active ? "true" : "false");
      });
    });
  }

  function bindUnitButtons() {
    var bar = f("units");
    if (!bar) return;
    bar.addEventListener("click", function (e) {
      var b = e.target.closest("button[data-val]");
      if (!b) return;
      var sys = b.parentNode.getAttribute("data-sys");
      prefs[sys] = b.getAttribute("data-val");
      savePrefs();
      render();
    });
  }

  // ------------------------------------------------------- tile layout (drag)

  var LAYOUT_KEY = "horizon.layout";
  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function columns() { return $$('.groups > .col'); }
  function tiles() { return $$('.groups [data-tile]'); }

  function saveLayout() {
    var layout = columns().map(function (col) {
      return $$(":scope > [data-tile]", col).map(function (t) { return t.getAttribute("data-tile"); });
    });
    try { localStorage.setItem(LAYOUT_KEY, JSON.stringify({ v: 1, cols: layout })); } catch (e) { /* ignore */ }
    var reset = f("reset-layout");
    if (reset) reset.hidden = false;
  }

  function restoreLayout() {
    var saved;
    try { saved = JSON.parse(localStorage.getItem(LAYOUT_KEY)); } catch (e) { saved = null; }
    if (!saved || !saved.cols) return;
    var cols = columns();
    saved.cols.forEach(function (ids, i) {
      if (!cols[i]) return;
      ids.forEach(function (id) {
        var t = $('.groups [data-tile="' + id + '"]');
        if (t) cols[i].appendChild(t);
      });
    });
    var reset = f("reset-layout");
    if (reset) reset.hidden = false;
  }

  // Animate tiles from their old positions to their new ones (FLIP).
  function withFlip(mutate, skip) {
    if (reduceMotion) { mutate(); return; }
    var before = new Map();
    tiles().forEach(function (t) { if (t !== skip) before.set(t, t.getBoundingClientRect()); });
    mutate();
    before.forEach(function (r, t) {
      var n = t.getBoundingClientRect();
      var dx = r.left - n.left, dy = r.top - n.top;
      if (!dx && !dy) return;
      t.style.transition = "none";
      t.style.transform = "translate(" + dx + "px," + dy + "px)";
      t.getBoundingClientRect(); // force reflow
      t.style.transition = "transform 200ms ease";
      t.style.transform = "";
      animating.add(t);
      var done = function () {
        animating.delete(t);
        t.style.transition = "";
        t.removeEventListener("transitionend", done);
      };
      t.addEventListener("transitionend", done);
      setTimeout(done, 260); // in case transitionend never fires
    });
  }

  var animating = new Set();

  function inside(r, x, y) { return x >= r.left && x <= r.right && y >= r.top && y <= r.bottom; }

  // Where would the dragged tile go for a pointer at (x, y)? null = stay put.
  function dropTarget(x, y, dragged) {
    // Over the tile's own slot: nothing to do.
    if (inside(dragged.getBoundingClientRect(), x, y)) return null;
    var list = tiles();
    for (var i = 0; i < list.length; i++) {
      var t = list[i];
      // Skip ourselves and tiles still sliding into place (their rects are mid-animation).
      if (t === dragged || animating.has(t)) continue;
      var r = t.getBoundingClientRect();
      if (!inside(r, x, y)) continue;
      var sideBySide = r.width < t.parentNode.getBoundingClientRect().width * 0.75;
      var before = sideBySide ? x < r.left + r.width / 2 : y < r.top + r.height / 2;
      return { parent: t.parentNode, ref: before ? t : t.nextElementSibling };
    }
    // Below the last tile of a column (desktop layout): drop at the end of that column.
    var cols = columns();
    for (var j = 0; j < cols.length; j++) {
      var c = cols[j].getBoundingClientRect();
      if (!c.width || x < c.left || x > c.right) continue;
      var kids = $$(":scope > [data-tile]", cols[j]).filter(function (k) { return k !== dragged; });
      var last = kids[kids.length - 1];
      if (!last || y > last.getBoundingClientRect().bottom) return { parent: cols[j], ref: null };
    }
    return null;
  }

  function startDrag(e, tile) {
    if (e.button !== undefined && e.button !== 0) return;
    e.preventDefault();
    var rect = tile.getBoundingClientRect();
    var offX = e.clientX - rect.left, offY = e.clientY - rect.top;
    var startX = e.clientX, startY = e.clientY;
    var ghost = null, moved = false, lastX = e.clientX, lastY = e.clientY, scrollRaf = 0;
    // Listen on window: moving the tile in the DOM releases any pointer capture on the grip.

    function begin() {
      moved = true;
      ghost = tile.cloneNode(true);
      $$("iframe", ghost).forEach(function (fr) { fr.replaceWith(document.createElement("div")); });
      ghost.classList.add("drag-ghost");
      ghost.removeAttribute("data-tile");
      ghost.style.width = rect.width + "px";
      ghost.style.height = rect.height + "px";
      document.body.appendChild(ghost);
      tile.classList.add("is-placeholder");
      document.body.classList.add("is-dragging");
    }

    function autoscroll() {
      var edge = 70, speed = 0;
      if (lastY < edge) speed = -Math.ceil((edge - lastY) / 4);
      else if (lastY > window.innerHeight - edge) speed = Math.ceil((lastY - (window.innerHeight - edge)) / 4);
      if (speed) { window.scrollBy(0, speed); place(lastX, lastY); }
      scrollRaf = requestAnimationFrame(autoscroll);
    }

    function place(x, y) {
      ghost.style.left = (x - offX) + "px";
      ghost.style.top = (y - offY) + "px";
      var target = dropTarget(x, y, tile);
      if (!target) return;
      if (target.ref === tile || (target.parent === tile.parentNode && target.ref === tile.nextElementSibling)) return;
      if (target.ref === null && target.parent === tile.parentNode && !tile.nextElementSibling) return;
      withFlip(function () { target.parent.insertBefore(tile, target.ref); }, tile);
    }

    function onMove(ev) {
      lastX = ev.clientX; lastY = ev.clientY;
      if (!moved) {
        if (Math.abs(ev.clientX - startX) + Math.abs(ev.clientY - startY) < 6) return;
        begin();
        scrollRaf = requestAnimationFrame(autoscroll);
      }
      place(ev.clientX, ev.clientY);
    }

    function onUp() {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
      cancelAnimationFrame(scrollRaf);
      if (!moved) return;
      var to = tile.getBoundingClientRect();
      var finish = function () {
        if (ghost) ghost.remove();
        tile.classList.remove("is-placeholder");
        document.body.classList.remove("is-dragging");
      };
      if (reduceMotion) finish();
      else {
        ghost.style.transition = "left 160ms ease, top 160ms ease, box-shadow 160ms ease";
        ghost.style.left = to.left + "px";
        ghost.style.top = to.top + "px";
        ghost.style.boxShadow = "none";
        setTimeout(finish, 170);
      }
      saveLayout();
    }

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
  }

  // Keyboard: arrows move the focused tile up/down within a column or to the next column.
  function keyMove(e, tile) {
    var cols = columns();
    var col = tile.parentNode, ci = cols.indexOf(col);
    var moved = true;
    withFlip(function () {
      switch (e.key) {
        case "ArrowUp":
          if (tile.previousElementSibling) col.insertBefore(tile, tile.previousElementSibling); else moved = false;
          break;
        case "ArrowDown":
          if (tile.nextElementSibling) col.insertBefore(tile.nextElementSibling, tile); else moved = false;
          break;
        case "ArrowLeft":
        case "ArrowRight":
          var next = cols[ci + (e.key === "ArrowLeft" ? -1 : 1)];
          if (!next) { moved = false; break; }
          var idx = $$(":scope > [data-tile]", col).indexOf(tile);
          var kids = $$(":scope > [data-tile]", next);
          next.insertBefore(tile, kids[idx] || null);
          break;
        default:
          moved = false;
      }
    });
    if (moved) {
      e.preventDefault();
      $(".grip", tile).focus();
      saveLayout();
    }
  }

  function initLayout() {
    restoreLayout();
    tiles().forEach(function (tile) {
      var grip = $(".grip", tile);
      if (!grip) return;
      grip.addEventListener("pointerdown", function (e) { startDrag(e, tile); });
      grip.addEventListener("keydown", function (e) { keyMove(e, tile); });
    });
    var reset = f("reset-layout");
    if (reset) {
      reset.addEventListener("click", function () {
        try { localStorage.removeItem(LAYOUT_KEY); } catch (e) { /* ignore */ }
        location.reload();
      });
    }
  }

  // ---------------------------------------------------------------- polling

  function poll() {
    fetch("data.json?_=" + Date.now(), { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) {
        state.data = d;
        state.lastOk = now();
        render();
      })
      .catch(function () { /* keep showing what we have; stale chip will appear */ })
      .then(function () {
        var every = (state.data && state.data.meta.refresh) || 60;
        setTimeout(poll, Math.max(15, every) * 1000);
      });
  }

  // ------------------------------------------------------------------ MQTT

  var MQTT_UNITS = {
    F: "degree_F", C: "degree_C", mph: "mile_per_hour", kph: "km_per_hour", mps: "meter_per_second",
    knot: "knot", inch_per_hour: "inch_per_hour", mm_per_hour: "mm_per_hour", cm_per_hour: "cm_per_hour",
    Wpm2: "watt_per_meter_squared"
  };

  function findRow(id) {
    var d = state.data, out = null;
    ["atmosphere", "wind", "water", "light"].forEach(function (g) {
      ((d[g] && d[g].rows) || []).forEach(function (r) { if (r.id === id) out = r; });
    });
    return out;
  }

  function patch(target, value, unit) {
    if (!target || value === null || isNaN(value)) return;
    var to = target.u || unit;
    target.v = unit && to ? convertValue(value, unit, to) : value;
    target.u = to;
  }

  function onLoop(pkt) {
    var d = state.data;
    if (!d) return;
    var vals = {};
    Object.keys(pkt).forEach(function (k) {
      var i = k.indexOf("_");
      var obs = i > 0 ? k.slice(0, i) : k;
      var unit = i > 0 ? (MQTT_UNITS[k.slice(i + 1)] || null) : null;
      vals[obs] = { v: parseFloat(pkt[k]), u: unit };
    });
    if (vals.outTemp) { patch(d.hero.temp, vals.outTemp.v, vals.outTemp.u); var r = findRow("outTemp"); if (r) patch(r.val, vals.outTemp.v, vals.outTemp.u); }
    if (vals.windSpeed && d.wind) patch(d.wind.speed, vals.windSpeed.v, vals.windSpeed.u);
    if (vals.windDir && d.wind && !isNaN(vals.windDir.v)) {
      d.wind.dir = Math.round(vals.windDir.v);
      d.wind.ordinal = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"][Math.round((vals.windDir.v % 360) / 22.5) % 16];
    }
    [["windGust", "windGust"], ["rainRate", "rainRate"], ["radiation", "radiation"], ["UV", "UV"]].forEach(function (p) {
      if (vals[p[0]]) { var row = findRow(p[1]); if (row) patch(row.val, vals[p[0]].v, vals[p[0]].u); }
    });
    if (pkt.dateTime) d.meta.record_ts = Math.max(d.meta.record_ts, parseFloat(pkt.dateTime));
    render();
  }

  function startMqtt() {
    var meta = state.data && state.data.meta;
    if (!meta || !meta.mqtt_ws_url) return;
    var s = document.createElement("script");
    s.src = "https://unpkg.com/mqtt@5/dist/mqtt.min.js";
    s.onload = function () {
      try {
        var client = window.mqtt.connect(meta.mqtt_ws_url, { reconnectPeriod: 10000 });
        client.on("connect", function () { client.subscribe(meta.mqtt_topic || "weather/loop"); });
        client.on("message", function (_, msg) {
          try { onLoop(JSON.parse(msg.toString())); } catch (e) { /* ignore bad packet */ }
        });
      } catch (e) { /* MQTT is optional */ }
    };
    document.head.appendChild(s);
  }

  // ------------------------------------------------------------------ start

  function init() {
    var embedded = document.getElementById("hz-data");
    try { state.data = JSON.parse(embedded.textContent); } catch (e) { state.data = null; }
    bindUnitButtons();
    initLayout();
    document.documentElement.classList.add("hz-js");
    render();
    setInterval(tick, 15000);
    var every = (state.data && state.data.meta.refresh) || 60;
    setTimeout(poll, Math.max(15, every) * 1000);
    startMqtt();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
