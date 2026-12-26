"""Upplands Väsby: the municipality's "Ishallar" page (Vilundaparken)

Page layout (as of Nov 2026): a Sitevision page whose <main> holds a weekly
template as a table:

    <table>
      <caption>Allmänhetens åkning (Ishall B), från vecka 44</caption>
      <thead><tr><th>Dag</th><th>Tid</th><th>Klubba</th></tr></thead>
      <tbody>
        <tr><td>Måndag</td><td>14.00-15.45</td><td>Klubba tillåten</td></tr>
        <tr><td>Fredag</td><td>Stängt</td><td> </td></tr>
        <tr><td>Lördag förmiddag</td><td>11.00-13.45</td><td>Klubba ej tillåten</td></tr>
        <tr><td>Lördag kväll</td><td>18.30-20.45</td><td>Klubba tillåten</td></tr> ...

The caption names the rink ("Ishall B" = the unheated tent hall; Ishall A has no
public skating listed) and when the template starts ("från vecka 44"; an optional
"till/t.o.m. vecka N" is honoured too; from Dec 2026 a range, "vecka 44–51"). Each table with such a caption is expanded
with `expand_weekly` over `recurring_window(today, season start, season end)`.
From Dec 2026 the captions leave the rink out ("Allmänhetens åkning vecka 44–51"); the
page then says "Allmänhetens åkning sker i ishall B (tälthallen)", which names it for every
table without one. Neither -> ParseError.
The day cell may carry a suffix ("förmiddag", "kväll"); only the weekday is used.
Stick comes from the Klubba column per row; there is no page-wide default.

A table whose caption names one week instead ("Allmänhetens åkning (Ishall B), under
jullovet vecka 52", "… vecka 1 2027") holds that week's times (Dec 2026, Christmas): it
replaces the weekly template from that Monday to Sunday ("Stängt"/"Stängt för
allmänheten" = no skating that day), and such weeks that follow on from the covered range
extend it.

Any other table, or a line
outside the table that looks like a time or mentions closures/holidays, becomes a
warning so a human can check it. "Senast uppdaterad: 27 oktober 2026" at the
bottom is `source_updated`.
"""
from __future__ import annotations

import copy
import re
from datetime import date, timedelta

from bs4 import BeautifulSoup, Tag

from .common import (
    STICK_UNKNOWN, AdapterResult, BadTimeRange, HallResult, ParseError, Slot,
    expand_weekly, http_get, iso_week_monday, iso_week_sunday, norm_space,
    recurring_window, slugify, stick_from_text, sv_date, time_ranges, weekday_number,
    week_year,
)

NAME = "upplands-vasby-web"
MUNICIPALITY = "Upplands Väsby"
SOURCE_URL = "https://www.upplandsvasby.se/uppleva-och-gora/idrott-motion-och-friluftsliv/ishallar"

FACILITY = "Vilundaparkens ishall"

CAPTION_RE = re.compile(r"allmänhetens\s+åkning", re.I)
# "Allmänhetens åkning sker i ishall B (tälthallen)."
PAGE_RINK_RE = re.compile(r"allmänhetens\s+åkning\s+sker\s+i\s+ishall\s+([A-Z])\b", re.I)
RINK_RE = re.compile(r"\(\s*Ishall\s+([A-Z])\s*\)", re.I)
FROM_WEEK_RE = re.compile(r"från\s+(?:och\s+med\s+)?(?:v\.?|vecka)\s*(\d{1,2})", re.I)
# "vecka 44–51", "v. 44 - v. 51": the template's first and last week.
WEEK_RANGE_RE = re.compile(r"(?:v\.?|vecka)\s*(\d{1,2})\s*[–—-]\s*(?:(?:v\.?|vecka)\s*)?(\d{1,2})\b", re.I)
TO_WEEK_RE = re.compile(r"(?:till|t\.\s*o\.\s*m\.?|tom)\s+(?:och\s+med\s+)?(?:v\.?|vecka)\s*(\d{1,2})", re.I)
CLOSED_RE = re.compile(r"^(stängt|stängd|inställt|inställd|ingen\s+åkning|-|–)(\s+för\s+allmänheten)?$", re.I)
# "under jullovet vecka 52", "vecka 1 2027": a table for that one week only.
ONE_WEEK_RE = re.compile(r"(?:\bunder\s+[a-zåäö]+\s+)?\b(?:v\.?|vecka)\s*(\d{1,2})(?:\s+(\d{4}))?\b", re.I)
UPDATED_RE = re.compile(r"Senast\s+uppdaterad:?\s*(\d{1,2})\s+([a-zåäö]+)\s+(\d{4})", re.I)
# Lines outside the template that may describe times we would otherwise miss.
SUSPICIOUS_RE = re.compile(
    r"\d{1,2}[.:]\d{2}\s*[-–]\s*\d{1,2}[.:]?\d{0,2}"
    r"|\b(stängt|stängd|inställ\w*|avvikande)\b"
    r"|\b(höst|jul|sport|påsk|sommar|vinter)lov"
    r"|\b(julafton|juldag|nyårsafton|nyårsdag|trettondag|helgdag)",
    re.I,
)
EXPECTED_HEADERS = ["dag", "tid", "klubba"]


def fetch() -> dict[str, str]:
    return {"page": http_get(SOURCE_URL)}


def hall_id(rink_letter: str) -> str:
    return "upplands-vasby-" + slugify(f"{FACILITY} {rink_letter}")


def _season(caption: str, today: date) -> tuple[date | None, date | None]:
    """Season start/end from the caption. Unrecognised period wording -> ParseError."""
    rest = RINK_RE.sub("", caption)
    lo = hi = None
    m = WEEK_RANGE_RE.search(rest)
    if m:
        w1, w2 = int(m.group(1)), int(m.group(2))
        lo = iso_week_monday(week_year(w1, today), w1)
        y = lo.isocalendar()[0] + (1 if w2 < w1 else 0)
        hi = iso_week_sunday(y, w2)
        if re.search(r"\d", rest.replace(m.group(0), "")):
            raise ParseError(f"Unrecognised period in caption {caption!r}")
        return lo, hi
    m = FROM_WEEK_RE.search(rest)
    if m:
        w = int(m.group(1))
        lo = iso_week_monday(week_year(w, today), w)
        rest = rest.replace(m.group(0), "")
    m = TO_WEEK_RE.search(rest)
    if m:
        w = int(m.group(1))
        y = week_year(w, today)
        if lo and iso_week_sunday(y, w) < lo:
            y += 1  # "från vecka 44 till vecka 10" spans the new year
        hi = iso_week_sunday(y, w)
        rest = rest.replace(m.group(0), "")
    if re.search(r"\d", rest):
        raise ParseError(f"Unrecognised period in caption {caption!r}")
    return lo, hi


def _one_week(caption: str, today: date) -> tuple[date, date] | None:
    """(Monday, Sunday) when the caption names a single week and no från/till period."""
    rest = RINK_RE.sub("", caption)
    if FROM_WEEK_RE.search(rest) or TO_WEEK_RE.search(rest) or WEEK_RANGE_RE.search(rest):
        return None
    m = ONE_WEEK_RE.search(rest)
    if not m:
        return None
    if re.search(r"\d", rest.replace(m.group(0), "")):
        raise ParseError(f"Unrecognised period in caption {caption!r}")
    w = int(m.group(1))
    y = int(m.group(2)) if m.group(2) else week_year(w, today)
    try:
        return iso_week_monday(y, w), iso_week_sunday(y, w)
    except ValueError:
        raise ParseError(f"Invalid week in caption {caption!r}") from None


def _merge_from_start(spans: list[tuple[date, date]]) -> tuple[date, date]:
    """The run of back-to-back spans that starts with the earliest one."""
    spans = sorted(spans)
    lo, hi = spans[0]
    for a, b in spans[1:]:
        if a > hi + timedelta(days=1):
            break
        hi = max(hi, b)
    return lo, hi


def _parse_table(table: Tag, caption: str, warnings: list[str],
                 page_rink: str | None = None) -> tuple[str, str, list[Slot]]:
    m = RINK_RE.search(caption)
    if not m and not page_rink:
        raise ParseError(f"No 'Ishall X' in caption {caption!r}")
    letter = (m.group(1) if m else page_rink).upper()
    hid = hall_id(letter)
    headers = [norm_space(th.get_text()).lower() for th in table.select("thead th")]
    if headers != EXPECTED_HEADERS:
        raise ParseError(f"Unexpected table headers {headers!r}")
    slots: list[Slot] = []
    rows = table.select("tbody tr")
    if not rows:
        raise ParseError(f"Empty schedule table {caption!r}")
    for tr in rows:
        cells = [norm_space(td.get_text(" ")) for td in tr.find_all(["td", "th"])]
        line = " | ".join(cells)
        if len(cells) != 3:
            warnings.append(f"{hid}: unexpected row {line!r}")
            continue
        day, tid, klubba = cells
        wd = weekday_number(day.split(" ")[0]) if day else None
        if wd is None:
            warnings.append(f"{hid}: unknown weekday in {line!r}")
            continue
        try:
            ranges = time_ranges(tid)
        except BadTimeRange as exc:
            warnings.append(f"{hid}: bad time in {line!r}: {exc}")
            continue
        if not ranges:
            if not CLOSED_RE.match(tid):
                warnings.append(f"{hid}: could not read {line!r}")
            continue
        stick = stick_from_text(klubba)
        note = None
        if stick is None:
            stick, note = STICK_UNKNOWN, (klubba or None)
        for s, e in ranges:
            if s < "05:00":
                warnings.append(f"{hid}: time outside 05-24 in {line!r}")
                continue
            slot = Slot(weekday=wd, start=s, end=e, stick=stick, note=note)
            if slot not in slots:
                slots.append(slot)
    return hid, f"Ishall {letter}", slots


def parse(raw: dict[str, str], today: date) -> AdapterResult:
    soup = BeautifulSoup(raw["page"], "lxml")
    main = soup.find("main")
    if main is None:
        raise ParseError("Page has no <main>")

    warnings: list[str] = []
    halls: dict[str, HallResult] = {}
    windows: list[tuple[date, date]] = []
    weeks: list[tuple[str, date, date, list[Slot]]] = []  # one-week tables: hall, Monday, Sunday, slots
    found = False
    pm = PAGE_RINK_RE.search(norm_space(main.get_text(" ")))
    page_rink = pm.group(1) if pm else None
    for table in main.find_all("table"):
        cap_el = table.find("caption")
        caption = norm_space(cap_el.get_text()) if cap_el else ""
        if not CAPTION_RE.search(caption):
            warnings.append(f"unrecognised table on page: {norm_space(table.get_text(' '))[:120]!r}")
            continue
        found = True
        week = _one_week(caption, today)
        hid, rink, slots = _parse_table(table, caption, warnings, page_rink)
        hall = halls.setdefault(hid, HallResult(hall_id=hid, name=FACILITY, rink=rink))
        if week is not None:
            if week[1] >= today:
                weeks.append((hid, week[0], week[1], slots))
            continue
        season_from, season_to = _season(caption, today)
        window = recurring_window(today, season_from, season_to)
        if window is None:
            if season_to is not None and season_to < today:
                continue  # a template whose weeks are over ("vecka 44–51" after week 51)
            warnings.append(f"{hid}: template {caption!r} is not valid within the next weeks")
            continue
        windows.append(window)
        hall.sessions += expand_weekly(slots, window[0], window[1], SOURCE_URL)

    if not found:
        raise ParseError("No 'Allmänhetens åkning' table found – has the page layout changed?")

    # A one-week table (holidays) replaces the weekly times for those seven days. Weeks that
    # follow on from what is covered extend it; a week after a gap waits until it joins up.
    if weeks:
        spans = windows + [(max(mon, today), sun) for _, mon, sun, _ in weeks]
        if not windows:
            spans = sorted(spans)
        lo, hi = _merge_from_start(spans)
        for hid, mon, sun, slots in weeks:
            a, b = max(mon, today, lo), min(sun, hi)
            if a > b:
                continue
            hall = halls[hid]
            hall.sessions = [x for x in hall.sessions if not mon.isoformat() <= x.date <= sun.isoformat()]
            hall.sessions += expand_weekly(slots, a, b, SOURCE_URL)
        windows = [(lo, hi)]

    for hall in halls.values():
        uniq = {(x.date, x.start, x.end, x.stick): x for x in hall.sessions}
        hall.sessions = sorted(uniq.values(), key=lambda x: (x.date, x.start, x.end))

    # Text outside the schedule table(s) that might hold extra times or closures.
    rest = copy.copy(main)
    for t in rest.find_all("table"):
        t.decompose()
    for br in rest.find_all("br"):
        br.replace_with("\n")
    lines = [norm_space(x) for x in rest.get_text("\n").split("\n")]
    updated = None
    for line in lines:
        if not line:
            continue
        if SUSPICIOUS_RE.search(line):
            warnings.append(f"unhandled text that may affect the schedule: {line!r}")
    m = UPDATED_RE.search(" ".join(lines))
    if m:
        updated = sv_date(m.group(1), m.group(2), today, m.group(3)).isoformat() + "T00:00"

    if not windows:
        window = recurring_window(today)
        windows.append(window)
    return AdapterResult(
        covers_from=min(w[0] for w in windows).isoformat(),
        covers_to=max(w[1] for w in windows).isoformat(),
        source_updated=updated,
        halls=halls,
        warnings=warnings,
    )
