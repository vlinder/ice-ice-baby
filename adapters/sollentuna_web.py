"""Sollentuna kommun: sollentuna.se, "Skridskoåkning i Sollentuna".

Page layout (as of Nov 2026): one editor text block. Under the heading

    <h2>Allmänhetens åkning på Sollentunavallen</h2>

the page lists one or more weeks, each as

    <h2>Vecka 45:</h2>                       (or "Vecka 44 HÖSTLOV")
    <h3>Måndag</h3>
    <ul><li>B-hallen: klockan 10.00-12.30 - Med klubba.</li> ...</ul>
    <h3>Tisdag</h3>
    <ul><li>Ingen allmänhetens åkning!</li></ul>
    ...

until the next non-"Vecka" <h2> ("Boka ishallarna och bandyplanen"). The two
halls are Sollentunavallen A-hallen and B-hallen; a hall without a line on a
listed day has no public skating that day. Weeks are often published one day
at a time, so a week only covers Monday up to its last listed weekday.

Judgment calls:
- Weeks that ended before today are skipped without parsing.
- A time followed by a linked or ALL-CAPS label instead of stick wording
  (e.g. "A-hallen: klockan 11.00-14.45 - <a>BUSSTER</a>", the municipality's
  holiday activity programme) is a separate, non-public activity: it is skipped
  with a warning (never silently dropped). Such a label standing on its own under the
  day's list ("BUSSTER Skridskodisco", Jan 2027) gives a warning, since it is not clear
  which time it marks. Other unknown wording gives
  stick "unknown" with the wording in `note`.
- Both A-hallen and B-hallen are always emitted (the page's schedule covers
  both halls of Sollentunavallen), plus any other "X-hallen" the page names.
- "Bandyplan: klockan 09.00-14.50." (from Nov 2026) is the outdoor bandy field,
  emitted as rink "Bandyplanen" when the page lists it; the page gives no stick
  wording for it, so stick is "unknown".
- Empty headings (only a non-breaking space) are ignored.
- If the page lists only past weeks, the halls are emitted with no sessions and
  `covers` set to the last listed week (i.e. in the past: unknown from today).
- From Dec 2026 the weeks are <h3> headings with <h4> days, a week may be named
  ("Julveckan, vecka 52"), and a day heading carries its date ("Fredag 18 december",
  "Lördag, 26 december"). The date must match the weekday in that week; otherwise the
  day is skipped with a warning.
- A weekday list without a "Vecka NN" heading (as the page looks from 2 Nov
  2026) is the standing weekly schedule for the season, expanded over
  `recurring_window(today)` like every other weekly schedule. A dated
  "Vecka NN" list, when present, replaces the weekly
  schedule from its Monday up to its last listed day.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from bs4 import BeautifulSoup, Tag

from .common import (
    STICK_UNKNOWN, AdapterResult, BadTimeRange, HallResult, ParseError, Session,
    TIME_RANGE_RE, hhmm, http_get, iso_week_monday, norm_space, recurring_window, slugify,
    stick_from_text, sv_date, time_ranges, week_year, weekday_number,
)

NAME = "sollentuna-web"
MUNICIPALITY = "Sollentuna"
SOURCE_URL = "https://www.sollentuna.se/uppleva--gora/idrott-och-motion/sport---och-idrottsaktiviteter/skridskoakning/"

FACILITY = "Sollentunavallen"
KNOWN_RINKS = ["A-hallen", "B-hallen"]

SECTION_RE = re.compile(r"^allmänhetens åkning på sollentunavallen", re.I)
# "Vecka 45:", "Vecka 44 HÖSTLOV", "Julveckan, vecka 52"
WEEK_RE = re.compile(r"^(?:[a-zåäö]+\s*,\s*)?vecka\s+(\d{1,2})(?!\s*[–\-]\s*\d)\b", re.I)
WEEK_START_RE = re.compile(r"^(?:[a-zåäö]+\s*,\s*)?vecka\b", re.I)
DAY_DATE_RE = re.compile(r"\b(\d{1,2})\s+(januari|februari|mars|april|maj|juni|juli|augusti|september|"
                         r"oktober|november|december)\b", re.I)
LINE_RE = re.compile(r"^(?:([A-ZÅÄÖ])-hallen|(bandyplan(?:en)?))\s*:\s*(.*)$", re.I)
NONE_RE = re.compile(r"ingen\s+allmänhetens\s+åkning|inställ|stängt|stängd", re.I)
CLOSED_SEASON_RE = re.compile(r"ingen allmänhetens åkning|säsongen är (slut|avslutad)|stängt för säsongen", re.I)
UPDATED_RE = re.compile(r"sidan uppdaterades\s+(\d{1,2})\s+([a-zåäö]+)\s+(\d{4})", re.I)


def fetch() -> dict[str, str]:
    return {"page": http_get(SOURCE_URL)}


def hall_id(rink: str) -> str:
    return "sollentuna-" + slugify(FACILITY) + "-" + slugify(rink)


def _source_updated(soup: BeautifulSoup, today: date) -> str | None:
    t = soup.select_one(".c-page-info time[datetime]")
    if t and re.fullmatch(r"\d{4}-\d{2}-\d{2}", t["datetime"].strip()):
        return t["datetime"].strip() + "T00:00"
    m = UPDATED_RE.search(norm_space(soup.get_text(" ")))
    if m:
        return sv_date(m.group(1), m.group(2), today, m.group(3)).isoformat() + "T00:00"
    return None


class _Halls:
    """Collects sessions per hall, deduplicating and checking hours."""

    def __init__(self) -> None:
        self.halls: dict[str, HallResult] = {}
        self.warnings: list[str] = []
        for rink in KNOWN_RINKS:
            self.hall(rink)

    def hall(self, rink: str) -> HallResult:
        hid = hall_id(rink)
        return self.halls.setdefault(hid, HallResult(hall_id=hid, name=FACILITY, rink=rink))

    def add(self, rink: str, day: date, start: str, end: str, stick: str, note: str | None) -> None:
        hall = self.hall(rink)
        if start < "05:00" or end > "24:00":
            self.warnings.append(f"{hall.hall_id}: {day} {start}–{end} outside 05–24, skipped")
            return
        key = (day.isoformat(), start, end, stick)
        if any((s.date, s.start, s.end, s.stick) == key for s in hall.sessions):
            return
        hall.sessions.append(Session(date=day.isoformat(), start=start, end=end, stick=stick,
                                     source_url=SOURCE_URL, note=note))


CLOCK_RE = re.compile(r"\b(\d{1,2})[.:](\d{2})\b")
# Words that join times, not wording about the session: "klockan 10.00-12.00 och klockan 16.00-19.00".
JOIN_WORDS_RE = re.compile(r"\b(klockan|kl|och|samt)\b\.?", re.I)


def _parse_day(lis: list[Tag], day: date, out: _Halls) -> None:
    """One day's list. A line naming no rink and no time range ("Grillen tänds klockan 11.00")
    is information for visitors: it becomes a note on the session open at the time it names,
    or else on the sessions of the rink in the line above it."""
    last_rink: str | None = None
    notes: list[tuple[str, str | None]] = []
    for li in lis:
        line = norm_space(li.get_text(" "))
        if not line:
            continue
        rink = _parse_line(li, day, out)
        if rink:
            last_rink = rink
        elif rink is None and not TIME_RANGE_RE.search(line) and not NONE_RE.search(line):
            notes.append((line, last_rink))
        elif rink is None and not (NONE_RE.search(line) and not TIME_RANGE_RE.search(line)):
            out.warnings.append(f"{day}: unexpected line {line!r}")
    for text, after in notes:
        sessions = [s for h in out.halls.values() for s in h.sessions if s.date == day.isoformat()]
        m = CLOCK_RE.search(text)
        at = hhmm(m.group(1), m.group(2)) if m else None
        target = [s for s in sessions if at and s.start <= at < s.end]
        if not target and after:
            target = [s for s in out.hall(after).sessions if s.date == day.isoformat()]
        if not target:
            out.warnings.append(f"{day}: no session to attach {text!r} to")
            continue
        for s in target:
            if text not in (s.note or ""):
                s.note = f"{s.note}; {text}" if s.note else text


def _parse_line(li: Tag, day: date, out: _Halls) -> str | None | bool:
    """A rink's line -> its sessions are added and the rink is returned (False if the line
    named a rink but could not be read). None for a line that names no rink."""
    line = norm_space(li.get_text(" "))
    m = LINE_RE.match(line)
    if not m:
        return None
    rink = m.group(1).upper() + "-hallen" if m.group(1) else "Bandyplanen"
    rest = m.group(3)
    try:
        ranges = time_ranges(rest)
    except BadTimeRange as exc:
        out.warnings.append(f"{hall_id(rink)} {day}: could not read {line!r} ({exc})")
        return False
    if not ranges:
        if NONE_RE.search(rest) and not re.search(r"\d", rest):
            out.hall(rink)
            return rink
        out.warnings.append(f"{hall_id(rink)} {day}: could not read {line!r}")
        return False
    trailing = norm_space(JOIN_WORDS_RE.sub(" ", TIME_RANGE_RE.sub(" ", rest)))
    trailing = trailing.strip(" -–.,:!")
    stick = stick_from_text(trailing)
    note = None
    if stick is None:
        if trailing and (li.find("a") is not None or trailing.isupper()):
            out.warnings.append(
                f"{hall_id(rink)} {day}: {'/'.join(s + '–' + e for s, e in ranges)} is marked {trailing!r} "
                "(separate activity, not public skating) – skipped")
            return rink
        stick, note = STICK_UNKNOWN, (trailing or None)
    for s, e in ranges:
        out.add(rink, day, s, e, stick, note)
    return rink


def parse(raw: dict[str, str], today: date) -> AdapterResult:
    soup = BeautifulSoup(raw["page"], "lxml")
    heading = next((h for h in soup.find_all("h2") if SECTION_RE.match(norm_space(h.get_text()))), None)
    if heading is None:
        raise ParseError("Heading 'Allmänhetens åkning på Sollentunavallen' not found – layout changed?")

    out = _Halls()
    weeks: list[tuple[date, date]] = []          # (monday, last listed day) of current/future weeks
    past_weeks: list[tuple[date, date]] = []
    monday: date | None = None
    past = False
    day: date | None = None
    listed: list[int] = []
    section_text: list[str] = []

    def close_week() -> None:
        if monday is None:
            return
        last = monday + timedelta(days=max(listed)) if listed else None
        if last is None:
            if not past:
                raise ParseError(f"Week starting {monday} lists no days")
            return
        (past_weeks if past else weeks).append((monday, last))

    updated = _source_updated(soup, today)
    template: dict[int, list[Tag]] = {}  # weekday -> <li> lines of the weekly schedule
    template_day: int | None = None

    for el in heading.find_next_siblings():
        text = norm_space(el.get_text(" "))
        if el.name in ("h3", "h4") and not text:
            continue  # an empty heading (only a non-breaking space), as on the page from 27 Nov 2026
        if el.name in ("h2", "h3") and WEEK_START_RE.match(text):
            m = WEEK_RE.match(text)
            if not m:
                raise ParseError(f"Unrecognised week heading {text!r}")
            close_week()
            w = int(m.group(1))
            monday = iso_week_monday(week_year(w, today), w)
            past = monday + timedelta(days=6) < today
            day, listed = None, []
            continue
        if monday is None and el.name in ("h3", "h4", "ul", "ol"):
            # Before any "Vecka NN" heading: the standing weekly schedule.
            if el.name in ("h3", "h4"):
                template_day = weekday_number(text.split(" ")[0])
                if template_day is None:
                    raise ParseError(f"Unrecognised day heading {text!r} in the weekly schedule")
                template.setdefault(template_day, [])
            elif template_day is not None:
                template[template_day] += el.find_all("li")
            if text:
                section_text.append(text)
            continue
        if el.name in ("h1", "h2"):
            break  # end of the skating section
        if not text:
            continue
        section_text.append(text)
        if monday is None:
            continue  # text before the first week heading
        if el.name in ("h3", "h4"):
            wd = weekday_number(text.split(" ")[0])
            if wd is None:
                raise ParseError(f"Unrecognised day heading {text!r} in week of {monday}")
            day = monday + timedelta(days=wd)
            listed.append(wd)
            dm = DAY_DATE_RE.search(text)
            if dm and not past:
                try:
                    named = sv_date(dm.group(1), dm.group(2), day)
                except ParseError:
                    named = None
                if named != day:
                    out.warnings.append(f"week of {monday}: date does not match the week in {text!r}")
                    day = None
            continue
        if past:
            continue
        if day is None:
            if TIME_RANGE_RE.search(text):
                out.warnings.append(f"week of {monday}: time outside a day heading: {text!r}")
            continue
        if el.name in ("ul", "ol"):
            _parse_day(el.find_all("li", recursive=False) or el.find_all("li"), day, out)
        elif TIME_RANGE_RE.search(text) or LINE_RE.match(text):
            out.warnings.append(f"{day}: unexpected line {text!r}")
        elif re.search(r"\b[A-ZÅÄÖ]{4,}\b", text):
            # "BUSSTER Skridskodisco" under the day's list: a label that may mark one of
            # the times above as a separate activity. We cannot tell which, so say so.
            out.warnings.append(f"{day}: label outside a time line {text!r}")
    close_week()

    empty_reason = None
    if template:
        lo, hi = recurring_window(today)
        # A dated week replaces the weekly schedule up to its last listed day.
        in_weeks = lambda d: any(m <= d <= last for m, last in weeks)  # noqa: E731
        d = lo
        while d <= hi:
            if not in_weeks(d):
                _parse_day(template.get(d.weekday(), []), d, out)
            d += timedelta(days=1)
        out.warnings = list(dict.fromkeys(out.warnings))  # the same line warns once, not per date
        covers_from = min([lo] + [w[0] for w in weeks])
        covers_to = max([hi] + [w[1] for w in weeks])
    elif weeks:
        covers_from, covers_to = min(w[0] for w in weeks), max(w[1] for w in weeks)
    elif past_weeks:
        covers_from, covers_to = max(past_weeks)
    elif section_text and CLOSED_SEASON_RE.search(" ".join(section_text)):
        covers_from, covers_to = recurring_window(today)
        empty_reason = "Page lists no public skating weeks (season closed)"
    else:
        raise ParseError("No 'Vecka NN' schedule found under the public skating heading")

    for h in out.halls.values():
        h.sessions.sort(key=lambda s: (s.date, s.start, s.end))
    return AdapterResult(
        covers_from=covers_from.isoformat(),
        covers_to=covers_to.isoformat(),
        source_updated=updated,
        halls=out.halls,
        warnings=out.warnings,
        empty_reason=empty_reason,
    )
