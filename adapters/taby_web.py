"""Täby kommun: taby.se, "Skridskor och ishall".

Page layout (as of Nov 2026): under "Ishallar", one collapsible per hall
(<h3><a aria-controls="ID"><span>Hägernäs ishall</span></a></h3> + <div id="ID">).
Each body is a run of <p> lines with bold block headings:

    Vecka 44, höstlovet                    -> dated week: lines are that week's days
    Måndag 14.00–15.45 med klubba
    Lördag Stängd
    Vecka 45
    Måndag 12.30–14.15 med klubba
    Ordinarie tider, vecka 45–vecka 10     -> weekly template for that season
    Måndagar 15.00–15.45 utan klubba

followed by contact lines (phone, address). A paragraph "Allmänhetens åkning
2026" states the overall period ("26 oktober (höstlovet) till och med vecka 10").

Rules:
- A "Vecka NN" block covers Monday of that week up to its last listed weekday;
  blocks that ended before today are skipped unread.
- "Ordinarie tider, vecka A–vecka B", or a bare "Vecka A - Vecka B" (Hägernäs,
  from Nov 2026), is a weekly template expanded with `expand_weekly` over
  `recurring_window(today, Monday of A, Sunday of B)`; dates covered by a
  current "Vecka NN" block for the same hall override it. A hall may have
  several templates for different weeks; overlapping ones raise ParseError.
- `covers` is set per hall (Hägernäs lists single weeks, Tibble has a weekly
  template), and the adapter-wide range is their union. A hall whose blocks are
  all in the past gets its last block's (past) range, i.e. unknown from today.
- Each line carries its own stick wording ("med klubba"/"utan klubba"); there is
  no default. "Stängd" means no public skating that day.
- A day line whose time does not parse (e.g. the typo "13.300–15.15") is
  skipped with a warning.
- A line for one date, "Söndagen den 10:de Januari är Allmis flyttad till 10,00-11,45
  på grund av U16 DM", replaces that date's times (decimal commas read as dots; a
  cancellation empties the day). It has no stick wording, so the moved session keeps the
  weekly schedule's rule for that weekday when there is exactly one; it is marked changed.
  A date beyond what the page covers is read when it comes within range.
- Inside a "Vecka NN" block a day line may carry its date ("Måndag 21/12 15,00-15,45 utan
  klubba", Tibble's jullov from Dec 2026); the date must match the weekday in that week, and
  decimal commas are read as dots. A holiday name may stand in for the weekday ("Juldagen
  12,00-15,45 med klubba", "Nyårsafton STÄNGT"): only fixed-date holidays are known, and the
  date must fall in the block's week, otherwise the line is skipped with a warning.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from bs4 import BeautifulSoup, Tag

from .common import (
    STICK_UNKNOWN, TIME_RANGE_RE, AdapterResult, BadTimeRange, HallResult, ParseError,
    Session, Slot, expand_weekly, http_get, iso_week_monday, iso_week_sunday, norm_space,
    recurring_window, slugify, stick_from_text, sv_date, time_ranges, week_year,
    weekday_number,
)

NAME = "taby-web"
MUNICIPALITY = "Täby"
SOURCE_URL = "https://www.taby.se/uppleva-och-gora/idrott-och-motion/skridskor-och-ishall"

HALLS = ["Hägernäs ishall", "Tibble ishall"]

WEEK_RE = re.compile(r"^vecka\s+(\d{1,2})(?:\s*,.*)?$", re.I)
WEEKLY_RE = re.compile(r"^ordinarie\s+tider\b.*?vecka\s+(\d{1,2})\s*[–—-]\s*(?:vecka\s+)?(\d{1,2})\b", re.I)
# A bare week range ("Vecka 46 - Vecka 51") is a weekly template for those weeks too.
WEEK_RANGE_RE = re.compile(r"^vecka\s+(\d{1,2})\s*[–—-]\s*(?:vecka\s+)?(\d{1,2})$", re.I)
# Something that looks like a block heading we don't know ("Jullovet", "Vecka 52–1").
HEADING_LIKE_RE = re.compile(r"^(vecka|ordinarie)\b|lov(et)?\b", re.I)
CLOSED_RE = re.compile(r"^(stängd|stängt|inställd|ingen\b.*)", re.I)
# Swedish phone numbers ("08-555 592 64") would otherwise read as a time range.
PHONE_RE = re.compile(r"\b0\d{1,3}\s*-\s*\d{2,3}(?:\s?\d{2,3}){1,3}\b")
# "Söndagen den 10:de Januari är Allmis flyttad till 10,00-11,45 på grund av U16 DM":
# a change for one date (weekday, day with an optional ":de"/"e"/"a", month, then the rest).
ONE_DATE_RE = re.compile(r"^([a-zåäö]+)\s+(?:den\s+)?(\d{1,2})(?::?(?:de|e|a))?\s+([a-zåäö]+)\b\s*(.*)$", re.I)
# Decimal commas inside such a line ("10,00-11,45"); a comma followed by a space separates times.
DECIMAL_COMMA_RE = re.compile(r"\b(\d{1,2}),(\d{2})\b")
# Fixed-date holidays that can stand in for a weekday in a "Vecka NN" block.
HOLIDAY_RE = re.compile(
    r"^(julafton|juldag(?:en)?|annandag(?:en|\s+jul)?|nyårsafton|nyårsdag(?:en)?|"
    r"trettondagsafton|trettondag(?:en|\s+jul)?)\b\s*(.*)$", re.I)
HOLIDAYS = {"julafton": (12, 24), "juldag": (12, 25), "annandag": (12, 26), "nyårsafton": (12, 31),
            "nyårsdag": (1, 1), "trettondagsafton": (1, 5), "trettondag": (1, 6)}
# "21/12" after the weekday in a day line.
DAY_DATE_RE = re.compile(r"^(\d{1,2})/(\d{1,2})(?!\d)\s*(.*)$")
UPDATED_RE = re.compile(r"senast uppdaterad:?\s*(\d{1,2})\s+([a-zåäö]+)\s+(\d{4})", re.I)


def fetch() -> dict[str, str]:
    return {"page": http_get(SOURCE_URL)}


def hall_id(name: str) -> str:
    return "taby-" + slugify(name)


def _body(soup: BeautifulSoup, name: str) -> Tag:
    for h in soup.find_all("h3"):
        if norm_space(h.get_text(" ")).lower() == name.lower():
            a = h.find("a", attrs={"aria-controls": True})
            body = soup.find(id=a["aria-controls"]) if a else h.find_next_sibling("div")
            if body is None:
                raise ParseError(f"No body for {name!r}")
            return body
    raise ParseError(f"Hall heading {name!r} not found – layout changed?")


def _lines(body: Tag) -> list[str]:
    out = []
    for p in body.find_all(["p", "li", "h4"]):
        for br in p.find_all("br"):
            br.replace_with("\n")
        for part in p.get_text().split("\n"):
            t = norm_space(part)
            if t:
                out.append(t)
    return out


def _day_word(line: str) -> tuple[int | None, tuple[int, int] | None, str] | None:
    """'Måndag 21/12 15,00-15,45 …' -> (0, (21, 12), '15,00-15,45 …');
    'Juldagen 12,00-15,45 …' -> (None, (25, 12), '12,00-15,45 …'). None if the line
    starts with neither a weekday nor a known holiday."""
    first, _, rest = line.partition(" ")
    wd = weekday_number(first)
    if wd is not None:
        dm = DAY_DATE_RE.match(rest.strip())
        if dm:
            return wd, (int(dm.group(1)), int(dm.group(2))), dm.group(3)
        return wd, None, rest
    hm = HOLIDAY_RE.match(line)
    if hm:
        key = next(k for k in HOLIDAYS if hm.group(1).lower().startswith(k))
        mon, day = HOLIDAYS[key]
        return None, (day, mon), hm.group(2)
    return None


def _day_times(line: str, rest: str, where: str, warnings: list[str]) -> list[tuple[str, str, str, str | None]]:
    """'14.00–15.45 med klubba' (the part after the day) -> [(start, end, stick, note)]."""
    rest = DECIMAL_COMMA_RE.sub(r"\1.\2", rest.strip())
    if CLOSED_RE.match(rest) and not re.search(r"\d", rest):
        return []
    try:
        ranges = time_ranges(rest)
    except BadTimeRange as exc:
        warnings.append(f"{where}: could not read {line!r} ({exc})")
        return []
    if not ranges:
        warnings.append(f"{where}: could not read {line!r}")
        return []
    wording = norm_space(TIME_RANGE_RE.sub(" ", rest)).strip(" ,.-–")
    stick = stick_from_text(wording)
    note = None
    if stick is None:
        stick, note = STICK_UNKNOWN, (wording or None)
    return [(s, e, stick, note) for s, e in ranges]


def _in_week(monday: date, day: int, month: int) -> date | None:
    """The date day/month in the week starting on monday, or None if it is not in that week."""
    for i in range(7):
        d = monday + timedelta(days=i)
        if (d.day, d.month) == (day, month):
            return d
    return None


def _one_date(line: str, today: date) -> tuple[date, str] | None:
    """'Söndagen den 10:de Januari är Allmis flyttad till …' -> (date, rest), else None."""
    m = ONE_DATE_RE.match(line)
    if not m or weekday_number(m.group(1)) is None:
        return None
    try:
        return sv_date(m.group(2), m.group(3), today), m.group(4)
    except (ParseError, KeyError, ValueError):
        return None  # "Måndagar 15.00 …": not a date


def _parse_hall(name: str, lines: list[str], today: date, warnings: list[str]) -> tuple[HallResult, date, date]:
    hid = hall_id(name)
    hall = HallResult(hall_id=hid, name=name, rink=None)
    dated: dict[date, list] = {}            # day -> [(s, e, stick, note)] from current week blocks
    week_spans: list[tuple[date, date]] = []
    past_spans: list[tuple[date, date]] = []
    # weekly templates: (window within the horizon, slots); their full week ranges for overlap checks
    templates: list[tuple[tuple[date, date], list[Slot]]] = []
    template_ranges: list[tuple[date, date]] = []
    slots: list[Slot] = []
    not_yet: tuple[date, date] | None = None

    # block state
    kind: str | None = None                 # "week" | "weekly" | "past" | "unknown"
    monday: date | None = None
    listed: list[int] = []

    def close() -> None:
        if kind in ("week", "past") and monday is not None and listed:
            span = (monday, monday + timedelta(days=max(listed)))
            (week_spans if kind == "week" else past_spans).append(span)

    one_offs: list[tuple[date, list[tuple[str, str]], str | None, str]] = []  # (day, times, stick, line)
    for line in lines:
        od = _one_date(line, today)
        if od is not None:
            day, rest = od
            if day.weekday() != weekday_number(line.split()[0]):
                warnings.append(f"{hid}: weekday does not match date in {line!r}")
                continue
            if day < today:
                continue
            rest = DECIMAL_COMMA_RE.sub(r"\1.\2", rest)
            try:
                ranges = time_ranges(rest)
            except BadTimeRange:
                ranges = []
            if not ranges and not CLOSED_RE.search(rest) and not re.search(r"inställ|stängt|stängd", rest, re.I):
                warnings.append(f"{hid}: could not read {line!r}")
                continue
            one_offs.append((day, ranges, stick_from_text(rest), line))
            continue
        wm, rm = WEEK_RE.match(line), WEEKLY_RE.match(line) or WEEK_RANGE_RE.match(line)
        if wm or rm:
            close()
            listed = []
            if wm:
                w = int(wm.group(1))
                monday = iso_week_monday(week_year(w, today), w)
                kind = "past" if monday + timedelta(days=6) < today else "week"
            else:
                w1, w2 = int(rm.group(1)), int(rm.group(2))
                s_from = iso_week_monday(week_year(w1, today), w1)
                s_to = iso_week_sunday(s_from.isocalendar()[0] + (1 if w2 < w1 else 0), w2)
                if any(s_from <= b and a <= s_to for a, b in template_ranges):
                    raise ParseError(f"{hid}: weekly blocks overlap at {line!r}")
                template_ranges.append((s_from, s_to))
                window = recurring_window(today, s_from, s_to)
                kind, monday = ("weekly" if window else "past"), None
                if window:
                    slots = []
                    templates.append((window, slots))
                if not window and s_to < today:
                    past_spans.append((s_from, s_to))
                elif not window:
                    # season starts beyond the horizon: no public times until then
                    not_yet = recurring_window(today)
            continue
        dw = _day_word(line)
        if dw is not None:
            wd, dm, rest = dw
            if kind is None or kind == "unknown" or (wd is None and kind == "weekly"):
                if TIME_RANGE_RE.search(DECIMAL_COMMA_RE.sub(r"\1.\2", line)):
                    warnings.append(f"{hid}: day line outside a known block: {line!r}")
                continue
            if kind in ("week", "past") and dm is not None:
                d = _in_week(monday, *dm)
                if d is None or (wd is not None and d.weekday() != wd):
                    if kind == "week":
                        warnings.append(f"{hid}: date does not match the week in {line!r}")
                    continue
                wd = d.weekday()
            elif dm is not None:
                warnings.append(f"{hid}: dated day line in a weekly template: {line!r}")
                continue
            if kind in ("week", "past"):
                listed.append(wd)
            if kind == "past":
                continue
            where = f"{hid} {monday + timedelta(days=wd)}" if kind == "week" else f"{hid} (weekly)"
            times = _day_times(line, rest, where, warnings)
            if kind == "week":
                day = monday + timedelta(days=wd)
                dated.setdefault(day, []).extend(times)
            else:
                slots += [Slot(wd, s, e, stick, note) for s, e, stick, note in times]
            continue
        if HEADING_LIKE_RE.search(line) and len(line) < 40 and not line.endswith(".") \
                and not TIME_RANGE_RE.search(line):
            close()
            kind, monday, listed = "unknown", None, []
            warnings.append(f"{hid}: unrecognised block heading {line!r}")
            continue
        if TIME_RANGE_RE.search(PHONE_RE.sub(" ", line)):
            warnings.append(f"{hid}: unexpected line with a time: {line!r}")
    close()

    def add(d: date, s: str, e: str, stick: str, note: str | None, changed: bool = False) -> None:
        if s < "05:00" or e > "24:00":
            warnings.append(f"{hid}: {d} {s}–{e} outside 05–24, skipped")
            return
        key = (d.isoformat(), s, e, stick)
        if any((x.date, x.start, x.end, x.stick) == key for x in hall.sessions):
            return
        hall.sessions.append(Session(date=d.isoformat(), start=s, end=e, stick=stick,
                                     source_url=SOURCE_URL, note=note, changed=changed))

    overridden: set[date] = set()
    # A one-date change replaces that day's times. Without stick wording of its own, a moved
    # session keeps the stick rule the weekly schedule has for that weekday, if it has one.
    for day, ranges, stick, line in one_offs:
        window = next(((w, ts) for w, ts in templates if w[0] <= day <= w[1]), None)
        in_week = any(a <= day <= b for a, b in week_spans)
        if window is None and not in_week:
            continue  # beyond what the page covers today; read again when it is
        overridden.add(day)
        if stick is None and window is not None:
            usual = {sl.stick for sl in window[1] if sl.weekday == day.weekday()}
            stick = usual.pop() if len(usual) == 1 else None
        for s, e in ranges:
            add(day, s, e, stick or STICK_UNKNOWN, None, changed=True)
    for a, b in week_spans:
        d = a
        while d <= b:
            if d not in overridden:
                overridden.add(d)
                for s, e, stick, note in dated.get(d, []):
                    add(d, s, e, stick, note)
            d += timedelta(days=1)
    for window, tslots in templates:
        for sess in expand_weekly(tslots, window[0], window[1], SOURCE_URL, skip=overridden):
            add(date.fromisoformat(sess.date), sess.start, sess.end, sess.stick, sess.note)

    spans = week_spans + [w for w, _ in templates] + ([not_yet] if not_yet else [])
    if spans:
        lo, hi = min(x[0] for x in spans), max(x[1] for x in spans)
    elif past_spans:
        lo, hi = max(past_spans, key=lambda x: x[1])
    else:
        raise ParseError(f"{hid}: no 'Vecka NN' or 'Ordinarie tider' block found")
    hall.sessions.sort(key=lambda s: (s.date, s.start, s.end))
    hall.covers_from, hall.covers_to = lo.isoformat(), hi.isoformat()
    return hall, lo, hi


def parse(raw: dict[str, str], today: date) -> AdapterResult:
    soup = BeautifulSoup(raw["page"], "lxml")
    warnings: list[str] = []
    halls: dict[str, HallResult] = {}
    ranges = []
    for name in HALLS:
        hall, lo, hi = _parse_hall(name, _lines(_body(soup, name)), today, warnings)
        halls[hall.hall_id] = hall
        ranges.append((lo, hi))

    updated = None
    m = UPDATED_RE.search(norm_space(soup.get_text(" ")))
    if m:
        updated = sv_date(m.group(1), m.group(2), today, m.group(3)).isoformat() + "T00:00"

    return AdapterResult(
        covers_from=min(r[0] for r in ranges).isoformat(),
        covers_to=max(r[1] for r in ranges).isoformat(),
        source_updated=updated,
        halls=halls,
        warnings=warnings,
    )
