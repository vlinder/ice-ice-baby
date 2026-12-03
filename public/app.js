"use strict";
// Static frontend: reads data/manifest.json, then the index of the data version it was built
// for, then each hall's schedule file.
const STALE_HOURS = 36;
const DAYS_AHEAD = 7;
const STICK = { shared: "Delad is", with_stick: "Med klubba", no_stick: "Utan klubba", unknown: "Okänt" };
const STICK_HELP = { shared: "en del med klubba, en del utan" };
const WD = ["söndag", "måndag", "tisdag", "onsdag", "torsdag", "fredag", "lördag"];
const MON = ["januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti", "september", "oktober", "november", "december"];

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const mins = (t) => { const [h, m] = t.split(":").map(Number); return h * 60 + m; };
const fmtT = (t) => t.replace(":", ".");

function stockholmNow() {
  const p = Object.fromEntries(new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Europe/Stockholm", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  }).formatToParts(new Date()).map((x) => [x.type, x.value]));
  return { date: `${p.year}-${p.month}-${p.day}`, minutes: Number(p.hour) * 60 + Number(p.minute) };
}
function addDays(iso, n) { const d = new Date(iso + "T12:00:00Z"); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); }
function dayInfo(iso) { const d = new Date(iso + "T12:00:00Z"); return { wd: WD[d.getUTCDay()], day: d.getUTCDate(), mon: MON[d.getUTCMonth()] }; }
function fmtStamp(iso) {
  if (!iso) return "okänt";
  return new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/Stockholm", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" }).format(new Date(iso));
}

const state = { index: null, halls: [], days: [], day: null, munis: new Set(), today: null, disco: false };

// Run timestamps live on the source (index.sources), not in the hall files.
// A hall whose new data is held back for review keeps older data while its source's
// fetched_at moves on, so the hold counts from held_since instead.
function isStale(h) {
  if (!h.data || h.data.status !== "ok") return true;
  const src = state.index.sources.find((s) => s.adapter === h.adapter);
  if (!src || !src.fetched_at) return true;
  let since = new Date(src.fetched_at).getTime();
  if (h.held_since) since = Math.min(since, new Date(h.held_since).getTime());
  return (Date.now() - since) / 36e5 > STALE_HOURS;
}
const isDisco = (s) => (s.tags || []).includes("disco");
const hasDisco = (h) => !!h.data && h.data.sessions.some(isDisco);
// With "Bara disco" on, only disco sessions count, and only halls that have disco at all are shown.
function sessionsOn(h, day) { return h.data ? h.data.sessions.filter((s) => s.date === day && (!state.disco || isDisco(s))) : []; }
function covered(h, day) { return !!h.data && h.data.covers.from <= day && day <= h.data.covers.to; }
function visibleHalls() { return state.halls.filter((h) => state.munis.has(h.municipality) && (!state.disco || hasDisco(h))); }
const BALL = `<span class="ball" aria-hidden="true"></span>`;
function chip(s) {
  if (!isDisco(s)) return `<span class="chip c-${s.stick}">${STICK[s.stick] || s.stick}${s.note ? ` · ${esc(s.note)}` : ""}</span>`;
  // The disco chip says "Disco", so a note that only says that is dropped; an unknown stick is not worth a chip.
  const note = s.note && !/^[\w-]*disco[\w-]*$/i.test(s.note.trim()) ? s.note : null;
  const stick = s.stick !== "unknown" || note ? `<span class="chip c-${s.stick}">${STICK[s.stick] || s.stick}${note ? ` · ${esc(note)}` : ""}</span>` : "";
  return `<span class="chips"><span class="dchip">${BALL}Disco</span>${stick}</span>`;
}
const SPARKLES = `<span class="sparkle" style="right:22px;top:12px" aria-hidden="true"></span><span class="sparkle" aria-hidden="true"></span><span class="sparkle" aria-hidden="true"></span>`;
function timeLink(s, cls = "") {
  return `<a class="${cls}" href="${esc(s.source_url)}" target="_blank" rel="noopener" title="Öppna källan för att verifiera">${fmtT(s.start)}–${fmtT(s.end)}</a>`;
}
function staleBadge(h) { return isStale(h) ? `<span class="badge" title="Kunde inte uppdateras nyligen">kan vara inaktuell</span>` : ""; }
// Parts of the source the pipeline could not read are skipped and listed as "problems"
// on the hall; tell visitors in plain words that times may be missing.
function problemText(h) {
  const ps = (h.data && h.data.problems) || [];
  if (!ps.length) return "";
  const texts = [...new Set(ps.map((p) => p.source_text).filter(Boolean))].slice(0, 3);
  return "En del av kommunens schema för den här hallen gick inte att läsa automatiskt, så tider kan saknas eller ha ändrats. " +
    "Kontrollera källan innan du åker." +
    (texts.length ? ` Det som inte gick att läsa: ${texts.map((x) => `”${x}”`).join(", ")}.` : "");
}
function problemBadge(h) {
  const t = problemText(h);
  return t ? `<span class="badge tip" tabindex="0" role="note" aria-label="${esc(t)}" data-tip="${esc(t)}">tider kan saknas</span>` : "";
}
const OUTDOOR_TEXT = "Utomhusis: tiderna gäller bara om vädret tillåter. Kontrollera källan innan du åker.";
function outdoorBadge(h) {
  return h.outdoor ? `<span class="badge out tip" tabindex="0" role="note" aria-label="${esc(OUTDOOR_TEXT)}" data-tip="${esc(OUTDOOR_TEXT)}">utomhus</span>` : "";
}
function hallBadges(h) { return outdoorBadge(h) + staleBadge(h) + problemBadge(h); }
// One tooltip element for all .tip badges, positioned in the viewport so containers
// with overflow:hidden cannot clip it. Shown on hover and on focus (tap on touch screens).
const tipBox = Object.assign(document.createElement("div"), { className: "tipbox", hidden: true });
tipBox.setAttribute("role", "tooltip");
document.body.append(tipBox);
function showTip(el) {
  tipBox.textContent = el.dataset.tip;
  tipBox.hidden = false;
  const r = el.getBoundingClientRect();
  const w = Math.min(320, window.innerWidth - 32);
  tipBox.style.width = `${w}px`;
  tipBox.style.left = `${Math.max(16, Math.min(r.left, window.innerWidth - w - 16))}px`;
  const below = r.bottom + 6;
  tipBox.style.top = `${below + tipBox.offsetHeight > window.innerHeight ? r.top - 6 - tipBox.offsetHeight : below}px`;
}
const hideTip = () => { tipBox.hidden = true; };
document.addEventListener("mouseover", (e) => { const t = e.target.closest(".tip"); if (t) showTip(t); });
document.addEventListener("mouseout", (e) => { if (e.target.closest(".tip") && document.activeElement !== e.target.closest(".tip")) hideTip(); });
document.addEventListener("focusin", (e) => { const t = e.target.closest(".tip"); if (t) showTip(t); else hideTip(); });
document.addEventListener("focusout", (e) => { if (e.target.closest(".tip")) hideTip(); });
window.addEventListener("scroll", hideTip, { passive: true });

// A hall file is only fetched when its version (a hash of its contents, in index.json) is
// new: unchanged halls reuse the data already loaded. The version is also put in the URL, so
// that URL always means the same contents and the browser may reuse its cached copy.
// The data version this page understands. data/manifest.json says where each version's
// index is; a page left open across a deploy that adds a new version keeps reading its own
// (it is still published), and is asked to reload once its version is deprecated or gone.
const DATA_MAJOR = "2";
const reloadLink = (text) => `<a href="">${text}</a>`;
async function locateIndex() {
  let m;
  try {
    const r = await fetch("data/manifest.json", { cache: "no-cache" });
    if (!r.ok) throw new Error(r.status);
    m = await r.json();
  } catch {
    // No manifest (older deploy, network hiccup): the version-2 index is at data/index.json.
    return { url: "data/index.json", base: "data/", notices: [] };
  }
  const notices = [];
  if (m.notice && m.notice.text) {
    const url = /^https:\/\//.test(m.notice.url || "") ? m.notice.url : null;
    notices.push(esc(m.notice.text) + (url ? ` <a href="${esc(url)}">Läs mer</a>` : ""));
  }
  const mine = m.versions && m.versions[DATA_MAJOR];
  if (!mine) {
    notices.push(`Sidan har uppdaterats och visar inte längre de senaste tiderna. Var snäll och ${reloadLink("ladda om sidan")}.`);
    return { url: null, base: null, notices };
  }
  if (mine.status !== "current") notices.push(`Det finns en nyare version av sidan. ${reloadLink("Ladda om sidan")}.`);
  const dir = mine.index.includes("/") ? mine.index.slice(0, mine.index.lastIndexOf("/") + 1) : "";
  return { url: "data/" + mine.index, base: "data/" + dir, notices };
}
function hallUrl(h) {
  const base = state.base || "data/";
  return h.version ? `${base}${h.schedule}?v=${h.version}` : `${base}${h.schedule}`;
}
async function sha12(buf) {
  const d = new Uint8Array(await crypto.subtle.digest("SHA-256", buf));
  return Array.from(d.slice(0, 6), (b) => b.toString(16).padStart(2, "0")).join("");
}
// -> { data, verified }: verified when the bytes match the version in index.json. A CDN or
// browser cache could still hold older bytes under the versioned URL, so a mismatch is
// fetched again past every cache; if it still does not match, the data is used but not
// remembered as that version, so the next refresh fetches it again.
async function fetchHall(h) {
  const get = async (cache) => {
    const r = await fetch(hallUrl(h), { cache });
    if (!r.ok) throw new Error(`${r.status} for ${h.schedule}`);
    return r.arrayBuffer();
  };
  if (!h.version || !globalThis.crypto?.subtle) {
    return { data: JSON.parse(new TextDecoder().decode(await get("no-cache"))), verified: false };
  }
  let buf = await get("force-cache");
  let ok = (await sha12(buf)) === h.version;
  if (!ok) {
    buf = await get("reload");
    ok = (await sha12(buf)) === h.version;
  }
  return { data: JSON.parse(new TextDecoder().decode(buf)), verified: ok };
}
async function fetchData(index, previous = []) {
  const known = new Map(previous.filter((h) => h.verified && h.data).map((h) => [h.id, h]));
  const results = await Promise.allSettled(index.halls.map((h) => {
    const old = known.get(h.id);
    if (old && old.version === h.version) return Promise.resolve({ data: old.data, verified: true });
    return fetchHall(h);
  }));
  return {
    index,
    halls: index.halls.map((h, i) => {
      const r = results[i].status === "fulfilled" ? results[i].value : { data: null, verified: false };
      return { ...h, data: r.data, verified: r.verified };
    }),
  };
}

async function load() {
  const loc = await locateIndex();
  state.notices = loc.notices;
  if (!loc.url) { $("alerts").innerHTML = loc.notices.map((a) => `<div class="alert" role="status">${a}</div>`).join(""); return; }
  state.base = loc.base;
  const index = await fetch(loc.url, { cache: "no-cache" }).then((r) => r.json());
  Object.assign(state, await fetchData(index));
  const now = stockholmNow();
  state.today = now;
  state.days = Array.from({ length: DAYS_AHEAD }, (_, i) => addDays(now.date, i));
  state.day = state.days[0];
  state.munis = new Set(state.halls.map((h) => h.municipality));
  renderStatic();
  render();
  planRefresh();
}

// Pick up new data while the page stays open. The update workflow runs on UPDATE_CRON
// (keep it in sync with .github/workflows/update.yml; a test checks this); we fetch
// REFRESH_DELAY_MIN after each run, when the data commit and deploy should be done,
// plus a random 0–REFRESH_JITTER_MIN minutes so open pages never all fetch at once.
// Scheduled runs can start late, so if the run's data is not out yet we look again
// REFRESH_DELAY_MIN (plus jitter) later, at most REFRESH_FOLLOWUPS times.
const UPDATE_CRON = "17 5,11,16 * * *"; // UTC
const REFRESH_DELAY_MIN = 15;
const REFRESH_JITTER_MIN = 5;
const REFRESH_FOLLOWUPS = 2;
let refreshAt = Infinity, refreshRun = null, followups = 0;
function nextUpdateRun(after) {
  const [minute, hours] = UPDATE_CRON.split(" ");
  const d = new Date(after);
  for (let day = 0; day < 2; day++, d.setUTCDate(d.getUTCDate() + 1)) {
    for (const h of hours.split(",").map(Number).sort((a, b) => a - b)) {
      const t = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate(), h, Number(minute));
      if (t > after) return t;
    }
  }
}
function planRefresh() {
  // The first run whose data is not out yet: also covers loading the page mid-deploy.
  refreshRun = nextUpdateRun(Date.now() - REFRESH_DELAY_MIN * 6e4);
  followups = 0;
  refreshAt = refreshRun + (REFRESH_DELAY_MIN + Math.random() * REFRESH_JITTER_MIN) * 6e4;
}
// Every run writes a new generated_at, so data from at or after the run's start is that run's.
const hasRunData = (index) => new Date(index.generated_at).getTime() >= refreshRun;
function planFollowup() {
  if (followups >= REFRESH_FOLLOWUPS) return planRefresh();
  followups++;
  refreshAt = Date.now() + (REFRESH_DELAY_MIN + Math.random() * REFRESH_JITTER_MIN) * 6e4;
}
async function refresh() {
  refreshAt = Infinity; // no second refresh while this one is in flight
  try {
    const loc = await locateIndex();
    const noticesChanged = loc.notices.join() !== (state.notices || []).join();
    state.notices = loc.notices;
    if (!loc.url) { renderStatic(); return; } // our version is gone: keep what we have, ask for a reload
    state.base = loc.base;
    const index = await fetch(loc.url, { cache: "no-cache" }).then((r) => r.json());
    if (hasRunData(index) || hasRunData(state.index)) planRefresh();
    if (noticesChanged) renderStatic();
    else planFollowup(); // the run is late (or failed): look again a bit later
    if (index.generated_at === state.index.generated_at) return; // nothing new: skip the hall files
    const next = await fetchData(index, state.halls);
    const allMunis = new Set(state.halls.map((h) => h.municipality));
    const picked = state.munis.size === allMunis.size ? null : state.munis;
    Object.assign(state, next);
    // renderStatic builds the filter from state.munis, so give it every municipality,
    // then put back what the visitor had picked.
    state.munis = new Set(state.halls.map((h) => h.municipality));
    if (!state.halls.some(hasDisco)) state.disco = false;
    renderStatic();
    if (picked) {
      const kept = [...picked].filter((m) => state.munis.has(m));
      if (kept.length) state.munis = new Set(kept);
    }
    const nowAll = state.munis.size === new Set(state.halls.map((h) => h.municipality)).size;
    $("munifilter").querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed",
      x.dataset.disco ? state.disco : x.dataset.all ? nowAll : !nowAll && state.munis.has(x.dataset.m)));
    render();
  } catch (err) {
    console.error(err); // keep showing what we have
    if (refreshAt === Infinity) planFollowup();
  }
}

function renderStatic() {
  const munis = [...state.munis].sort((a, b) => a.localeCompare(b, "sv"));
  $("munis").textContent = munis.length > 6
    ? `${munis.length} kommuner i Stockholms län`
    : munis.length > 1 ? `${munis.slice(0, -1).join(", ")} och ${munis[munis.length - 1]}` : munis.join("");
  $("checked").textContent = `Senast kontrollerad ${fmtStamp(state.index.generated_at)}.`;
  const alerts = [];
  for (const s of state.index.sources) {
    if (s.status !== "ok") alerts.push(`Källan för ${esc(s.municipality)} kunde inte läsas vid senaste kontrollen. Tiderna nedan är från ${fmtStamp(s.fetched_at)} och kan ha ändrats.`);
  }
  const ageH = (Date.now() - new Date(state.index.generated_at).getTime()) / 36e5;
  if (ageH > STALE_HOURS) alerts.push(`Datan har inte uppdaterats på ${Math.round(ageH)} timmar. Kontrollera tiderna hos källan.`);
  alerts.unshift(...(state.notices || []));
  $("alerts").innerHTML = alerts.map((a) => `<div class="alert" role="status">${a}</div>`).join("");
  const anyDisco = state.halls.some(hasDisco);
  $("legend").innerHTML = ["shared", "with_stick", "no_stick"].map((k) => `<span><i class="c-${k}"></i>${STICK[k]}${STICK_HELP[k] ? `: ${STICK_HELP[k]}` : ""}</span>`).join("") +
    (anyDisco ? `<span><i class="c-disco"></i>Disco</span>` : "");
  // With many municipalities: the first click shows only that one, later clicks add or
  // remove, and "Alla" (or removing the last one) shows everything again.
  $("munifilter").innerHTML = (munis.length > 1
    ? `<button type="button" data-all="1" aria-pressed="true">Alla</button>` +
      munis.map((m) => `<button type="button" data-m="${esc(m)}" aria-pressed="false">${esc(m)}</button>`).join("")
    : "") + (anyDisco ? `<button type="button" class="discofilter" data-disco="1" aria-pressed="false">${BALL}Bara disco</button>` : "");
  $("munifilter").onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.disco) {
      state.disco = !state.disco;
      b.setAttribute("aria-pressed", state.disco);
      render();
      return;
    }
    const all = state.munis.size === munis.length;
    if (b.dataset.all) state.munis = new Set(munis);
    else if (all) state.munis = new Set([b.dataset.m]);
    else if (state.munis.has(b.dataset.m)) state.munis.delete(b.dataset.m);
    else state.munis.add(b.dataset.m);
    if (state.munis.size === 0) state.munis = new Set(munis);
    const nowAll = state.munis.size === munis.length;
    $("munifilter").querySelectorAll("button:not([data-disco])").forEach((x) => x.setAttribute("aria-pressed",
      x.dataset.all ? nowAll : !nowAll && state.munis.has(x.dataset.m)));
    render();
  };
  $("sourcesList").innerHTML = [...state.index.sources].sort((a, b) => a.municipality.localeCompare(b.municipality, "sv")).map((s) =>
    `<li>${esc(s.municipality)}: <a href="${esc(s.source_url)}">${esc(new URL(s.source_url).host)}</a> – ${s.status === "ok" ? "läst" : "<strong>fel</strong> vid"} ${fmtStamp(s.last_attempt_at)}</li>`).join("");
}

function render() { renderDays(); renderList(); renderCalendar(); renderWeek(); renderMap(); }

// Keep "now" current while the page stays open: the calendar's now line and the dimming
// of passed times move every minute, and after midnight the day strip rolls forward.
function tick() {
  if (!state.today) return;
  if (Date.now() >= refreshAt) refresh();
  const now = stockholmNow();
  if (now.date === state.today.date && now.minutes === state.today.minutes) return;
  const newDay = now.date !== state.today.date;
  state.today = now;
  if (newDay) {
    const wasToday = state.day === state.days[0];
    state.days = Array.from({ length: DAYS_AHEAD }, (_, i) => addDays(now.date, i));
    if (wasToday || !state.days.includes(state.day)) state.day = state.days[0];
    render();
  } else if (state.day === now.date) {
    // Only the list and the calendar show the current time; leave the map (and any open popup) alone.
    renderList();
    renderCalendar();
  }
}
// Once a minute, just after the minute turns.
(function everyMinute() { setTimeout(() => { tick(); everyMinute(); }, 6e4 - (Date.now() % 6e4) + 50); })();
// Timers are slowed in background tabs and paused during sleep: catch up on return.
document.addEventListener("visibilitychange", () => { if (!document.hidden) tick(); });

function renderDays() {
  const hs = visibleHalls();
  $("days").innerHTML = state.days.map((d, i) => {
    const di = dayInfo(d);
    const n = hs.reduce((a, h) => a + sessionsOn(h, d).length, 0);
    const label = i === 0 ? "Idag" : i === 1 ? "Imorgon" : di.wd[0].toUpperCase() + di.wd.slice(1, 3);
    return `<button type="button" data-d="${d}" aria-pressed="${d === state.day}">${label} ${di.day}/${d.slice(5, 7) * 1}<small>${n} ${n === 1 ? "tid" : "tider"}</small></button>`;
  }).join("");
  $("days").onclick = (e) => { const b = e.target.closest("button"); if (b) { state.day = b.dataset.d; render(); } };
}

function dayTitle(d) { const di = dayInfo(d); return `${di.wd[0].toUpperCase() + di.wd.slice(1)} ${di.day} ${di.mon}`; }

function renderList() {
  const d = state.day;
  $("listTitle").textContent = `Lista – ${dayTitle(d)}`;
  const rows = [];
  for (const h of visibleHalls()) for (const s of sessionsOn(h, d)) rows.push({ h, s });
  rows.sort((a, b) => mins(a.s.start) - mins(b.s.start) || mins(a.s.end) - mins(b.s.end) || a.h.name.localeCompare(b.h.name, "sv"));
  const passed = (s) => d === state.today.date && mins(s.end) < state.today.minutes;
  $("list").innerHTML = rows.length ? rows.map(({ h, s }) => `<li${isDisco(s) ? ' class="disco"' : ""}${passed(s) ? ' style="opacity:.55"' : ""}>
      <div class="t">${timeLink(s)}</div>
      <div class="n">${esc(h.name)}${hallBadges(h)}<span class="sub">${esc(h.rink || "")}${h.rink ? " · " : ""}${esc(h.municipality)}${s.changed ? " · ändrad tid" : ""}</span>${chip(s)}</div>${isDisco(s) ? SPARKLES : ""}</li>`).join("")
    : `<li><div class="t">–</div><div class="n"><span class="empty">${state.disco ? "Ingen disco den här dagen." : "Inga tider den här dagen."}</span></div></li>`;
  const none = visibleHalls().filter((h) => covered(h, d) && !sessionsOn(h, d).length).map((h) => h.short_name);
  const unknown = visibleHalls().filter((h) => !covered(h, d)).map((h) => h.short_name);
  $("noneList").innerHTML = [
    none.length ? `${state.disco ? "Ingen disco" : "Inga tider"}: ${none.map(esc).join(", ")}.` : "",
    unknown.length ? `Inte publicerat än: ${unknown.map(esc).join(", ")}.` : "",
  ].filter(Boolean).join(" ");
}

function renderCalendar() {
  const d = state.day;
  $("calTitle").textContent = `Kalender – ${dayTitle(d)}`;
  const hs = visibleHalls();
  const all = hs.flatMap((h) => sessionsOn(h, d));
  let h0 = 8, h1 = 20;
  for (const s of all) { h0 = Math.min(h0, Math.floor(mins(s.start) / 60)); h1 = Math.max(h1, Math.ceil(mins(s.end) / 60)); }
  const pct = (m) => ((m - h0 * 60) / ((h1 - h0) * 60)) * 100;
  const hours = Array.from({ length: h1 - h0 + 1 }, (_, i) => h0 + i);
  const grid = hours.map((h) => `<span class="gl" style="left:${pct(h * 60)}%"></span>`).join("");
  const now = d === state.today.date && state.today.minutes >= h0 * 60 && state.today.minutes <= h1 * 60
    ? `<span class="now" style="left:${pct(state.today.minutes)}%" title="Nu"></span>` : "";
  const first = (h) => sessionsOn(h, d)[0];
  const sorted = [...hs].sort((a, b) => {
    const sa = first(a), sb = first(b);
    if (!sa || !sb) return (sa ? -1 : sb ? 1 : 0) || a.name.localeCompare(b.name, "sv");
    return mins(sa.start) - mins(sb.start) || mins(sa.end) - mins(sb.end);
  });
  $("cal").innerHTML = `<div class="axis"><div></div><div class="ticks">${hours.map((h) => `<span style="left:${pct(h * 60)}%">${String(h).padStart(2, "0")}</span>`).join("")}</div></div>` +
    sorted.map((h) => {
      const ss = sessionsOn(h, d);
      const bars = ss.map((s) => `<a class="bar c-${isDisco(s) ? "disco" : s.stick}" style="left:${pct(mins(s.start))}%;width:${pct(mins(s.end)) - pct(mins(s.start))}%" href="${esc(s.source_url)}" target="_blank" rel="noopener" title="${esc(h.name)} ${fmtT(s.start)}–${fmtT(s.end)}, ${isDisco(s) ? "Disco, " : ""}${STICK[s.stick]}">${fmtT(s.start)}–${fmtT(s.end)}${isDisco(s) ? " · Disco" : ""}</a>`).join("");
      const empty = covered(h, d) ? (state.disco ? "Ingen disco" : "Inga tider") : "Inte publicerat än";
      return `<div class="row"><div class="lbl"><b>${esc(h.name)}</b>${hallBadges(h)}<br><small>${esc(h.rink || h.municipality)}</small></div><div class="track">${grid}${now}${bars || `<span class="na">${empty}</span>`}</div></div>`;
    }).join("");
}

function renderWeek() {
  const hs = visibleHalls();
  const head = `<thead><tr><th>Hall</th>${state.days.map((d) => { const di = dayInfo(d); return `<th class="${d === state.day ? "sel" : ""}">${di.wd.slice(0, 3)} ${di.day}/${d.slice(5, 7) * 1}</th>`; }).join("")}</tr></thead>`;
  const body = hs.map((h) => `<tr><th>${esc(h.short_name)}${hallBadges(h)}<small>${esc(h.municipality)}</small></th>${state.days.map((d) => {
    if (!covered(h, d)) return `<td class="unk" title="Inte publicerat än">?</td>`;
    return `<td>${sessionsOn(h, d).map((s) => `<a${isDisco(s) ? ' class="dis"' : ""} href="${esc(s.source_url)}" target="_blank" rel="noopener" title="${isDisco(s) ? "Disco, " : ""}${STICK[s.stick]}"><i class="c-${s.stick}"></i>${fmtT(s.start)}–${fmtT(s.end)}</a>`).join("")}</td>`;
  }).join("")}</tr>`).join("");
  $("week").innerHTML = head + `<tbody>${body}</tbody>`;
}

let map, layer;
function renderMap() {
  $("mapTitle").textContent = `Karta – ${dayTitle(state.day)}`;
  if (typeof L === "undefined") { $("map").textContent = "Kartan kunde inte laddas."; return; }
  if (!map) {
    map = L.map("map", { scrollWheelZoom: false });
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 18, attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    }).addTo(map);
    layer = L.layerGroup().addTo(map);
  }
  layer.clearLayers();
  // Rinks of one facility share its name and coordinates: one marker per facility, with
  // each rink's week in the popup. Separate markers at one spot would hide each other.
  const sites = new Map();
  for (const h of visibleHalls()) {
    if (h.lat == null || h.lon == null) continue;
    const key = `${h.name}|${h.lat}|${h.lon}`;
    if (!sites.has(key)) sites.set(key, []);
    sites.get(key).push(h);
  }
  const pts = [];
  for (const hs of sites.values()) {
    const h0 = hs[0];
    const ss = hs.flatMap((h) => sessionsOn(h, state.day));
    const icon = L.divIcon({ className: "", html: `<div class="pin${ss.length ? (ss.some(isDisco) ? " disco" : "") : " off"}"></div>`, iconSize: [18, 18], iconAnchor: [9, 9] });
    const rinks = hs.map((h) => {
      const week = state.days.map((d) => {
        const x = sessionsOn(h, d);
        const di = dayInfo(d);
        const label = `${di.wd.slice(0, 3)} ${di.day}/${d.slice(5, 7) * 1}`;
        const val = !covered(h, d) ? "?" : x.length ? x.map((s) => `${timeLink(s)} <small>${isDisco(s) ? "Disco · " : ""}${STICK[s.stick]}</small>`).join(", ") : "–";
        return `<div${d === state.day ? ' style="font-weight:600"' : ""}>${label}: ${val}</div>`;
      }).join("");
      const head = hs.length > 1 || h.rink ? `<b>${esc(h.rink || h.short_name)}</b>${h.outdoor ? '<span class="badge out">utomhus</span>' : ""}` : "";
      const notes = [
        h.outdoor ? (hs.length > 1 ? "" : `<div class="badge out" style="margin:4px 0 0">utomhus</div>`) : "",
        isStale(h) ? '<div class="badge" style="margin:4px 0 0">kan vara inaktuell</div>' : "",
        problemText(h) ? `<div class="badge" style="margin:4px 0 0;white-space:normal">${esc(problemText(h))}</div>` : "",
      ].join("");
      return `<div class="rink">${hs.length > 1 ? head : ""}${notes}<div style="margin-top:4px">${week}</div></div>`;
    }).join("");
    const sub = hs.length > 1 ? esc(h0.municipality) : `${esc(h0.rink || "")}${h0.rink ? " · " : ""}${esc(h0.municipality)}`;
    const info = hs.find((h) => h.info_url)?.info_url;
    const html = `<b>${esc(h0.name)}</b><br><span style="color:var(--muted)">${sub}</span>${rinks}${info ? `<div style="margin-top:6px"><a href="${esc(info)}" target="_blank" rel="noopener">Om anläggningen</a></div>` : ""}`;
    L.marker([h0.lat, h0.lon], { icon, title: h0.name, zIndexOffset: ss.length ? 1000 : 0 }).bindPopup(html, { maxWidth: 300, maxHeight: hs.length > 1 ? 380 : null }).addTo(layer);
    pts.push([h0.lat, h0.lon]);
  }
  if (pts.length && !map._fitted) { map.fitBounds(pts, { padding: [30, 30] }); map._fitted = true; }
}

// Discoläge: an easter egg behind the mirror ball in the header (or typing "disco").
// The choice is remembered in this browser only.
function setDiscoMode(on) {
  document.documentElement.classList.toggle("disco", on);
  $("discoToggle").setAttribute("aria-pressed", on);
  $("discoOff").hidden = !on;
  try { on ? localStorage.setItem("discolage", "1") : localStorage.removeItem("discolage"); } catch { /* storage blocked */ }
}
$("discoToggle").onclick = () => setDiscoMode(!document.documentElement.classList.contains("disco"));
$("discoOff").onclick = () => setDiscoMode(false);
let typed = "";
document.addEventListener("keydown", (e) => {
  if (e.target.closest("input, textarea") || e.key.length !== 1) return;
  typed = (typed + e.key.toLowerCase()).slice(-5);
  if (typed === "disco") setDiscoMode(true);
});
try { if (localStorage.getItem("discolage") === "1") setDiscoMode(true); } catch { /* storage blocked */ }

load().catch((err) => {
  console.error(err);
  $("checked").textContent = "Kunde inte ladda datan. Försök igen om en stund.";
});
