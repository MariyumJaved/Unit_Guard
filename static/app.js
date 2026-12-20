/* Browser side: local storage, API calls, screen updates, language switch,
   share handling (design doc, section 8). All text comes from the i18n
   dictionaries served by /api/i18n. All numbers are computed by the server. */
(() => {
  "use strict";

  const KEY = "mrt.v1";
  const LANGS = ["en", "ur", "roman_ur"];
  const $ = (id) => document.getElementById(id);

  // ---------- storage (falls back to memory if the browser blocks it) ----------
  let storageOk = true;
  let memory = null;
  function load() {
    try {
      const raw = localStorage.getItem(KEY);
      return raw ? JSON.parse(raw) : null;
    } catch (_) { storageOk = false; return memory; }
  }
  function save() {
    memory = state;
    try { localStorage.setItem(KEY, JSON.stringify(state)); }
    catch (_) { storageOk = false; }
  }

  const todayISO = () => {
    const d = new Date();
    const p = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
  };

  let state = load() || {
    settings: {
      limit: 200, cycle_start: todayISO(), cycle_length: 30, start_reading: null,
      rate_window_days: 5, penalty_months: null, language: "en",
    },
    readings: [],          // {date, reading}
    closed: [],            // {start, end, total_units, under_limit}
    last: null,            // last result from the server, for offline use
  };
  state.settings.language = LANGS.includes(state.settings.language) ? state.settings.language : "en";

  // ---------- translations ----------
  let dict = { strings: {}, rtl: {} };
  async function loadDict() {
    try {
      const r = await fetch("/api/i18n");
      dict = await r.json();
      try { localStorage.setItem(KEY + ".i18n", JSON.stringify(dict)); } catch (_) {}
    } catch (_) {
      try { dict = JSON.parse(localStorage.getItem(KEY + ".i18n")) || dict; } catch (__) {}
    }
  }
  function t(key, params = {}) {
    const lang = state.settings.language;
    let s = (dict.strings[lang] || {})[key] ?? (dict.strings.en || {})[key] ?? key;
    return s.replace(/\{(\w+)\}/g, (_, k) => (k in params ? params[k] : `{${k}}`));
  }

  const fmt = (n) => (n === null || n === undefined ? "" : String(Math.round(n * 10) / 10));
  const fmtDate = (iso) => {
    const [y, m, d] = iso.split("-").map(Number);
    return new Date(y, m - 1, d).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  };

  // ---------- API ----------
  const settingsBody = () => ({
    limit: Number(state.settings.limit),
    cycle_start: state.settings.cycle_start,
    cycle_length: Number(state.settings.cycle_length),
    start_reading: Number(state.settings.start_reading),
    rate_window_days: Number(state.settings.rate_window_days),
  });
  async function api(path, body, expectJson = true) {
    const r = await fetch(path, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    if (!r.ok) {
      let code = "SERVER";
      try { code = (await r.json()).error || code; } catch (_) {}
      throw Object.assign(new Error(code), { code });
    }
    return expectJson ? r.json() : r.blob();
  }

  // ---------- rendering ----------
  function applyLanguage() {
    const lang = state.settings.language;
    const html = document.documentElement;
    html.lang = lang === "ur" ? "ur" : "en";
    html.dir = dict.rtl[lang] ? "rtl" : "ltr";
    document.title = t("app.title");
    document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
    const sel = $("lang");
    sel.innerHTML = "";
    LANGS.forEach((l) => {
      const o = document.createElement("option");
      o.value = l; o.textContent = t("lang." + l); o.selected = l === lang;
      sel.appendChild(o);
    });
  }

  function setMeter(text) {
    const m = $("meter");
    m.textContent = "";
    for (const ch of text) {
      const s = document.createElement("span");
      s.className = ch === "." ? "dot" : "cell";
      s.textContent = ch;
      m.appendChild(s);
    }
  }

  const ICONS = {
    safe: '<path d="M4 12l5 5L20 6" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>',
    warning: '<path d="M12 3l10 18H2z M12 10v5 M12 18v.5" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>',
    danger: '<path d="M12 3l10 18H2z M12 10v5 M12 18v.5" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>',
    over: '<path d="M5 5l14 14M19 5L5 19" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round"/>',
  };

  function renderResult(res) {
    const hero = $("hero");
    const status = res.status || "";
    hero.dataset.status = status;

    // big figure
    let big, cap, hint = "";
    if (res.allowance !== null && res.allowance !== undefined) {
      big = res.allowance.toFixed(1); cap = t("main.allowance"); hint = t("main.allowance_hint");
    } else if (res.units_over !== null && res.units_over !== undefined) {
      big = fmt(res.units_over); cap = t("main.over", { n: fmt(res.units_over) }); hint = t("main.over_hint");
    } else {
      big = fmt(res.used); cap = t("main.final", { used: fmt(res.used) });
    }
    setMeter(big);
    $("hero-cap").textContent = cap;
    $("hero-hint").textContent = hint;

    // status: colour + icon + label (NFR-3)
    const pill = $("status-pill");
    if (status) {
      pill.hidden = false;
      pill.innerHTML = `<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">${ICONS[status]}</svg>`;
      const span = document.createElement("span");
      span.textContent = t("status." + status);
      pill.appendChild(span);
    } else pill.hidden = true;

    // progress
    const empty = res.readings_count === 0;
    $("progress-wrap").hidden = empty;
    $("empty").hidden = !empty;
    if (!empty) {
      const limit = res.limit;
      const pct = Math.min(100, (res.used / limit) * 100);
      $("bar-fill").style.width = pct + "%";
      $("bar").setAttribute("aria-valuenow", Math.round(pct));
      const mark = $("bar-mark");
      mark.hidden = res.forecast === null;
      if (res.forecast !== null) {
        const fp = Math.min(100, (res.forecast / limit) * 100);
        mark.style.insetInlineStart = fp + "%";
      }
      $("used-of").textContent = t("main.used_of", { used: fmt(res.used), limit: fmt(limit) });
      $("days-left").textContent = t("main.days_left", { n: res.days_left });
      let line = "";
      if (res.need_more_readings) line = t("main.need_more");
      else {
        line = t("main.forecast", { n: fmt(res.forecast) });
        if (res.status !== "over") {
          line += ". " + (res.crosses_in_cycle
            ? t("main.cross", { date: fmtDate(res.cross_date) }) : t("main.no_cross"));
        }
      }
      $("forecast-line").textContent = line;
    }
    $("btn-share").hidden = empty;

    // banners
    const notes = [];
    if (!storageOk) notes.push(t("notice.no_storage"));
    if (res._offline) notes.push(t("err.SERVER"));
    (res.warnings || []).forEach((w) => { if (w === "NON_MONOTONIC" || w === "CYCLE_ENDED") notes.push(t("warn." + w)); });
    const b = $("banner");
    b.hidden = notes.length === 0;
    b.textContent = "";
    notes.forEach((n) => { const p = document.createElement("p"); p.textContent = n; b.appendChild(p); });
  }

  let editingDate = null;
  function renderHistory() {
    const ul = $("history");
    ul.textContent = "";
    const s = state.settings;
    const rows = [...state.readings].sort((a, b) => (a.date < b.date ? 1 : -1));
    $("history-sec").hidden = rows.length === 0;
    rows.forEach((r, i) => {
      const li = document.createElement("li");
      const older = rows[i + 1];
      const prevVal = older ? older.reading : Number(s.start_reading);
      if (editingDate === r.date) { li.appendChild(editRow(r)); ul.appendChild(li); return; }
      li.innerHTML = '<span class="when"></span><span class="val"></span>';
      li.querySelector(".when").textContent = r.date;
      const val = li.querySelector(".val");
      val.textContent = fmt(r.reading);
      const delta = document.createElement("span");
      delta.className = "delta"; delta.textContent = "+" + fmt(r.reading - prevVal);
      val.appendChild(delta);
      li.appendChild(rowBtn(t("history.edit"), () => { editingDate = r.date; renderHistory(); }));
      li.appendChild(rowBtn(t("history.delete"), () => deleteReading(r.date)));
      ul.appendChild(li);
    });
    if (rows.length) {
      const li = document.createElement("li");
      li.className = "base";
      li.innerHTML = '<span class="when"></span><span class="val"></span>';
      li.querySelector(".when").textContent = s.cycle_start;
      li.querySelector(".val").textContent = fmt(Number(s.start_reading));
      const tag = document.createElement("span");
      tag.className = "delta"; tag.textContent = t("history.start");
      li.querySelector(".val").appendChild(tag);
      ul.appendChild(li);
    }
  }
  function rowBtn(label, fn) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "row-btn"; b.textContent = label; b.addEventListener("click", fn);
    return b;
  }
  function editRow(r) {
    const wrap = document.createElement("div");
    wrap.className = "edit-row";
    const d = Object.assign(document.createElement("input"), { type: "date", value: r.date });
    const v = Object.assign(document.createElement("input"), { type: "number", value: r.reading, step: "any", min: 0 });
    v.inputMode = "decimal";
    d.setAttribute("aria-label", t("entry.date")); v.setAttribute("aria-label", t("entry.reading"));
    const actions = document.createElement("div");
    actions.className = "row-actions";
    actions.appendChild(rowBtn(t("history.save"), () => submitReading(d.value, v.value, r.date)));
    actions.appendChild(rowBtn(t("confirm.no"), () => { editingDate = null; renderHistory(); }));
    wrap.append(d, v, actions);
    return wrap;
  }

  // ---------- main refresh ----------
  async function refresh() {
    applyLanguage();
    renderHistory();
    if (state.settings.start_reading === null || state.settings.start_reading === "") {
      showEmptySetup();
      return;
    }
    let res;
    try {
      res = await api("/api/forecast", { settings: settingsBody(), readings: state.readings });
      state.last = res; save();
    } catch (e) {
      if (state.last) res = { ...state.last, _offline: true };
      else { msg("entry-msg", t("err." + (e.code === "INVALID_INPUT" ? "INVALID_INPUT" : "SERVER"))); return; }
    }
    renderResult(res);
    $("in-date").value = $("in-date").value || todayISO();
  }

  function showEmptySetup() {
    setMeter("0.0");
    $("hero-cap").textContent = t("main.allowance");
    $("hero-hint").textContent = t("main.empty_hint");
    $("status-pill").hidden = true; $("progress-wrap").hidden = true; $("empty").hidden = true;
    $("btn-share").hidden = true;
    $("hero").dataset.status = "";
    openSettings();
  }

  function msg(id, text) {
    const el = $(id);
    el.hidden = !text; el.textContent = text || "";
  }

  // ---------- reading flow ----------
  function confirmDialog(text) {
    return new Promise((resolve) => {
      const dlg = $("dlg-confirm");
      $("confirm-text").textContent = text;
      const done = (v) => { dlg.close(); $("confirm-yes").onclick = $("confirm-no").onclick = null; resolve(v); };
      $("confirm-yes").onclick = () => done(true);
      $("confirm-no").onclick = () => done(false);
      dlg.showModal();
    });
  }

  async function submitReading(dateStr, valueStr, replacing = null) {
    msg("entry-msg", "");
    const value = parseFloat(valueStr);
    if (!dateStr || !Number.isFinite(value) || value < 0) { msg("entry-msg", t("err.INVALID_INPUT")); return; }
    // when editing, validate against the log without the row being edited
    const base = state.readings.filter((r) => r.date !== replacing);
    let v;
    try {
      v = await api("/api/validate", { settings: settingsBody(), readings: base, new: { date: dateStr, reading: value } });
    } catch (e) { msg("entry-msg", t("err." + (e.code === "INVALID_INPUT" ? "INVALID_INPUT" : "SERVER"))); return; }

    if (!v.ok) { msg("entry-msg", t("err." + v.code, { prev: fmt(v.prev), next: fmt(v.next) })); return; }
    if (v.confirm && !(await confirmDialog(t("confirm." + v.code)))) return;

    if (v.code === "AFTER_CYCLE_END") {
      const res = await api("/api/forecast", { settings: settingsBody(), readings: [...base, { date: dateStr, reading: value }] });
      const ro = res.rollover;
      if (ro) {
        state.closed.push(ro.closed_cycle);
        state.settings.cycle_start = ro.new_cycle_start;
        state.settings.start_reading = ro.new_start_reading;
        state.readings = [];
      }
    } else {
      state.readings = [...base.filter((r) => r.date !== dateStr), { date: dateStr, reading: value }]
        .sort((a, b) => (a.date < b.date ? -1 : 1));
    }
    editingDate = null;
    save();
    $("in-reading").value = "";
    await refresh();
  }

  async function shrink(file, max = 1600) {
    const bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = Math.min(1, max / Math.max(bmp.width, bmp.height));
    const c = document.createElement("canvas");
    c.width = Math.round(bmp.width * scale);
    c.height = Math.round(bmp.height * scale);
    c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
    return new Promise((res) => c.toBlob(res, "image/jpeg", 0.85));
  }

  async function scanMeter(file) {
    if (!file) return;
    const btn = $("btn-scan");
    msg("entry-msg", "");
    btn.disabled = true;
    btn.textContent = t("scan.checking");
    try {
      const fd = new FormData();
      fd.append("file", await shrink(file), "meter.jpg");
      const r = await fetch("/api/read-meter", { method: "POST", body: fd });
      if (!r.ok) throw new Error("SERVER");
      const res = await r.json();
      if (res.reading !== null && res.reading !== undefined) {
        $("in-reading").value = res.reading;     // prefill only; user still taps Add
        $("in-reading").focus();
        msg("entry-msg", res.code === "LOW_CONFIDENCE" ? t("scan.low_confidence") : t("scan.check_digits"));
      } else {
        msg("entry-msg", t("err." + (res.code || "SERVER")));
      }
    } catch (_) {
      msg("entry-msg", t("err.SERVER"));
    } finally {
      btn.disabled = false;
      btn.textContent = t("scan.button");
      $("meter-photo").value = "";               // lets the same photo be picked again
    }
  }

  async function deleteReading(date) {
    if (!(await confirmDialog(t("history.confirm_delete")))) return;
    state.readings = state.readings.filter((r) => r.date !== date);
    save(); refresh();
  }

  // ---------- settings ----------
  function openSettings() {
    const s = state.settings;
    $("s-limit").value = s.limit; $("s-start").value = s.cycle_start;
    $("s-start-reading").value = s.start_reading ?? ""; $("s-length").value = s.cycle_length;
    $("s-window").value = s.rate_window_days; $("s-penalty").value = s.penalty_months ?? "";
    msg("settings-msg", "");
    if (!$("dlg-settings").open) $("dlg-settings").showModal();
  }
  function saveSettings() {
    const num = (id) => parseFloat($(id).value);
    const next = {
      limit: num("s-limit"), cycle_start: $("s-start").value, start_reading: num("s-start-reading"),
      cycle_length: num("s-length"), rate_window_days: num("s-window"),
      penalty_months: $("s-penalty").value === "" ? null : num("s-penalty"),
    };
    const bad = !(next.limit > 0) || !next.cycle_start || !(next.start_reading >= 0)
      || !(next.cycle_length >= 1 && next.cycle_length <= 366) || !(next.rate_window_days >= 1 && next.rate_window_days <= 31);
    if (bad) { msg("settings-msg", t("err.INVALID_INPUT")); return; }
    Object.assign(state.settings, next);
    save(); $("dlg-settings").close(); refresh();
  }

  // ---------- share ----------
  let cardBlob = null;
  async function openShare() {
    const res = state.last;
    if (!res) return;
    try {
      cardBlob = await api("/api/card", {
        language: state.settings.language, date: res.latest_date, limit: res.limit, used: Math.max(res.used, 0),
        allowance: res.allowance, forecast: res.forecast, units_over: res.units_over, status: res.status,
      }, false);
    } catch (e) { msg("entry-msg", t("err." + (e.code === "INVALID_INPUT" ? "INVALID_INPUT" : "SERVER"))); return; }
    const url = URL.createObjectURL(cardBlob);
    const img = $("card-img");
    if (img.dataset.url) URL.revokeObjectURL(img.dataset.url);
    img.src = url; img.dataset.url = url; img.alt = t("share.title");
    const text = t("share.text", { used: fmt(res.used), limit: fmt(res.limit), allowance: res.allowance !== null ? res.allowance.toFixed(1) : "0" })
      + " " + t("disclaimer");
    $("share-wa").href = "https://wa.me/?text=" + encodeURIComponent(text);
    $("share-native").dataset.text = text;
    $("dlg-share").showModal();
  }
  async function nativeShare() {
    const file = new File([cardBlob], "meter-status.png", { type: "image/png" });
    const data = { files: [file], text: $("share-native").dataset.text };
    if (navigator.canShare && navigator.canShare(data)) {
      try { await navigator.share(data); return; } catch (e) { if (e.name === "AbortError") return; }
    }
    download();
  }
  function download() {
    const a = document.createElement("a");
    a.href = $("card-img").src; a.download = "meter-status.png";
    document.body.appendChild(a); a.click(); a.remove();
  }

  // ---------- wiring ----------
  async function init() {
    await loadDict();
    $("in-date").value = todayISO();
    $("lang").addEventListener("change", (e) => { state.settings.language = e.target.value; save(); refresh(); });
    $("btn-settings").addEventListener("click", openSettings);
    $("btn-settings-save").addEventListener("click", saveSettings);
    $("btn-settings-close").addEventListener("click", () => $("dlg-settings").close());
    $("btn-add").addEventListener("click", () => submitReading($("in-date").value, $("in-reading").value));
    $("btn-scan").addEventListener("click", () => $("meter-photo").click());
    $("meter-photo").addEventListener("change", (e) => scanMeter(e.target.files[0]));
    $("in-reading").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $("btn-add").click(); } });
    $("btn-share").addEventListener("click", openShare);
    $("share-native").addEventListener("click", nativeShare);
    $("share-download").addEventListener("click", download);
    $("share-close").addEventListener("click", () => $("dlg-share").close());
    await refresh();
    if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
  init();
})();