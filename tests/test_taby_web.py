from datetime import date

import pytest

from adapters import taby_web as a
from adapters.common import ParseError
from conftest import FIXTURES

TODAY = date(2026, 11, 2)
HAG = "taby-hagernas-ishall"
TIB = "taby-tibble-ishall"


def _raw():
    return {"page": (FIXTURES / "taby_web.html").read_text(encoding="utf-8")}


@pytest.fixture(scope="module")
def result():
    return a.parse(_raw(), TODAY)


def _s(result, hid, day):
    return [(x.start, x.end, x.stick) for x in result.halls[hid].sessions if x.date == day]


def test_halls_and_meta(result):
    assert set(result.halls) == {HAG, TIB}
    assert result.halls[HAG].name == "Hägernäs ishall"
    assert result.source_updated == "2026-10-31T00:00"


def test_typo_warns_and_is_skipped(result):
    assert result.warnings == ["taby-hagernas-ishall 2026-11-07: could not read 'Lördag 13.300–15.15 utan klubba'"]
    assert _s(result, HAG, "2026-11-07") == []


def test_covers_per_hall(result):
    assert (result.halls[HAG].covers_from, result.halls[HAG].covers_to) == ("2026-11-02", "2026-11-08")
    assert (result.halls[TIB].covers_from, result.halls[TIB].covers_to) == ("2026-11-02", "2026-11-29")
    assert (result.covers_from, result.covers_to) == ("2026-11-02", "2026-11-29")


def test_sessions(result):
    assert _s(result, HAG, "2026-11-02") == [("12:30", "14:15", "with_stick")]
    assert _s(result, HAG, "2026-11-08") == [("13:30", "15:15", "with_stick")]
    assert len(result.halls[HAG].sessions) == 6
    assert _s(result, TIB, "2026-11-02") == [("15:00", "15:45", "no_stick")]
    assert _s(result, TIB, "2026-11-07") == [("12:00", "13:45", "with_stick")]
    assert _s(result, TIB, "2026-11-29") == [("12:00", "13:45", "no_stick")]
    assert len(result.halls[TIB].sessions) == 28


def test_holiday_week_overrides_template_and_closed_day():
    r = a.parse(_raw(), date(2026, 10, 27))
    assert _s(r, TIB, "2026-10-27") == [("12:00", "13:45", "with_stick")]
    assert _s(r, TIB, "2026-10-31") == []  # "Lördag Stängd"
    assert (r.halls[TIB].covers_from, r.halls[TIB].covers_to) == ("2026-10-26", "2026-11-23")
    assert (r.halls[HAG].covers_from, r.halls[HAG].covers_to) == ("2026-10-26", "2026-11-08")


def test_hall_with_only_past_weeks_has_past_covers():
    r = a.parse(_raw(), date(2026, 11, 10))
    assert r.halls[HAG].sessions == []
    assert (r.halls[HAG].covers_from, r.halls[HAG].covers_to) == ("2026-11-02", "2026-11-08")
    assert r.warnings == []  # the typo is in a past week now


def _page(hag: str, tib: str = "<p><strong>Ordinarie tider, vecka 45–vecka 10</strong></p><p>Måndagar 15.00–15.45 utan klubba</p>") -> dict:
    def coll(name, i, body):
        return f"""<div><h3><a aria-controls="c{i}"><span>{name}</span></a></h3><div id="c{i}">{body}</div></div>"""
    return {"page": f"<html><body><main>{coll('Hägernäs ishall', 1, hag)}{coll('Tibble ishall', 2, tib)}</main></body></html>"}


def test_unknown_wording_and_dedupe():
    r = a.parse(_page("<p>Vecka 45</p><p>Måndag 12.30–14.15 familjeåkning</p><p>Måndag 12.30–14.15 familjeåkning</p>"), TODAY)
    assert [(x.date, x.stick, x.note) for x in r.halls[HAG].sessions] == [("2026-11-02", "unknown", "familjeåkning")]
    assert (r.halls[HAG].covers_from, r.halls[HAG].covers_to) == ("2026-11-02", "2026-11-02")


def test_unrecognised_block_heading_warns():
    r = a.parse(_page("<p>Vecka 45</p><p>Måndag 12.30–14.15 med klubba</p><p>Jullovet</p><p>Måndag 10.00–11.00 med klubba</p>"), TODAY)
    assert any("Jullovet" in w for w in r.warnings)


def test_layout_change_fails_loudly():
    with pytest.raises(ParseError):
        a.parse({"page": "<html><body><h3>Ishallar</h3></body></html>"}, TODAY)
    with pytest.raises(ParseError):
        a.parse(_page("<p>Kontakta oss.</p>"), TODAY)


def test_week_range_heading_is_a_weekly_template():
    """The page from 27 Nov 2026: Hägernäs lists "Vecka 46 - Vecka 51" with one line per weekday."""
    raw = {"page": (FIXTURES / "taby_web_week_range.html").read_text(encoding="utf-8")}
    r = a.parse(raw, date(2026, 11, 27))
    assert r.warnings == []
    assert (r.halls[HAG].covers_from, r.halls[HAG].covers_to) == ("2026-11-27", "2026-12-20")
    assert _s(r, HAG, "2026-11-30") == [("12:30", "14:15", "with_stick")]
    assert _s(r, HAG, "2026-12-01") == [("12:30", "14:15", "no_stick")]
    assert _s(r, HAG, "2026-12-19") == [("13:30", "15:15", "no_stick")]
    assert _s(r, HAG, "2026-12-20") == [("13:30", "15:15", "with_stick")]
    assert len(r.halls[HAG].sessions) == 24  # Fri 27 Nov to Sun 20 Dec, one a day
    assert _s(r, TIB, "2026-11-30") == [("15:00", "15:45", "no_stick")]


def test_several_week_ranges_and_a_dated_week_override():
    r = a.parse(_page("<p>Vecka 45 - Vecka 46</p><p>Måndag 12.30–14.15 med klubba</p>"
                      "<p>Vecka 47–48</p><p>Måndag 10.00–11.00 utan klubba</p>"
                      "<p>Vecka 47</p><p>Måndag Stängd</p>"), TODAY)
    assert r.warnings == []
    assert _s(r, HAG, "2026-11-02") == _s(r, HAG, "2026-11-09") == [("12:30", "14:15", "with_stick")]
    assert _s(r, HAG, "2026-11-16") == []  # week 47: the dated block says closed
    assert _s(r, HAG, "2026-11-23") == [("10:00", "11:00", "no_stick")]
    assert r.halls[HAG].covers_to == "2026-11-29"


def test_overlapping_week_ranges_fail_loudly():
    with pytest.raises(ParseError):
        a.parse(_page("<p>Vecka 45 - Vecka 47</p><p>Måndag 12.30–14.15 med klubba</p>"
                      "<p>Vecka 47 - Vecka 48</p><p>Måndag 10.00–11.00 utan klubba</p>"), TODAY)


def test_moved_session_on_one_date():
    """The page from 3 Dec 2026: "Söndagen den 10:de Januari är Allmis flyttad till
    10,00-11,45 på grund av U16 DM" under Tibble's ordinary Sunday 12.00–13.45 utan klubba."""
    raw = {"page": (FIXTURES / "taby_web_one_date.html").read_text(encoding="utf-8")}
    r = a.parse(raw, date(2026, 12, 3))
    assert r.warnings == []  # 10 Jan is beyond what is covered today: no bogus Sunday times
    assert all(s.start >= "05:00" for s in r.halls[TIB].sessions)
    r = a.parse(raw, date(2026, 12, 20))  # 10 Jan within range
    assert r.warnings == []
    s = [x for x in r.halls[TIB].sessions if x.date == "2027-01-10"]
    assert [(x.start, x.end, x.stick, x.changed) for x in s] == [("10:00", "11:45", "no_stick", True)]
    assert _s(r, TIB, "2027-01-03") == [("12:00", "13:45", "no_stick")]  # other Sundays as usual


TIB_WEEKLY = ("<p>Ordinarie tider, vecka 45–vecka 10</p><p>Lördagar 12.00–13.45 med klubba</p>"
              "<p>Söndagar 12.00–13.45 utan klubba</p>")


def test_one_date_lines_cancel_carry_own_stick_and_check_the_weekday():
    hag = "<p>Vecka 45 - Vecka 51</p><p>Måndag 12.30–14.15 med klubba</p>"
    r = a.parse(_page(hag, TIB_WEEKLY + "<p>Lördag 7 november stängt</p>"
                      "<p>Söndagen den 8:e november flyttad till 9,00-10,30 med klubba</p>"), TODAY)
    assert r.warnings == []
    assert _s(r, TIB, "2026-11-07") == []
    assert _s(r, TIB, "2026-11-08") == [("09:00", "10:30", "with_stick")]
    assert _s(r, TIB, "2026-11-14") == [("12:00", "13:45", "with_stick")]
    r = a.parse(_page(hag, TIB_WEEKLY + "<p>Söndagen den 7 november flyttad till 9,00-10,30</p>"), TODAY)
    assert any("weekday does not match" in w for w in r.warnings)  # 7 Nov is a Saturday
    assert _s(r, TIB, "2026-11-07") == [("12:00", "13:45", "with_stick")]


# Jullov 2026 (page as of 20 Dec 2026): Tibble's day lines carry their date and decimal
# commas ("Måndag 21/12 15,00-15,45"), and both halls name holidays instead of weekdays.
JULLOV_TODAY = date(2026, 12, 20)


@pytest.fixture(scope="module")
def jullov():
    page = (FIXTURES / "taby_web_jullov.html").read_text(encoding="utf-8")
    return a.parse({"page": page}, JULLOV_TODAY)


def test_jullov_reads_cleanly(jullov):
    assert jullov.warnings == []


def test_jullov_holiday_names_stand_in_for_weekdays(jullov):
    assert _s(jullov, HAG, "2026-12-24") == []  # "Julafton STÄNGT"
    assert _s(jullov, HAG, "2026-12-25") == [("08:00", "12:00", "no_stick")]  # Juldagen
    assert _s(jullov, HAG, "2026-12-26") == [("09:00", "14:00", "with_stick")]  # Annandagen
    assert _s(jullov, HAG, "2026-12-31") == [] and _s(jullov, HAG, "2027-01-01") == []
    assert _s(jullov, TIB, "2026-12-25") == [("12:00", "15:45", "with_stick")]
    assert _s(jullov, TIB, "2026-12-26") == [("13:00", "15:45", "no_stick")]


def test_jullov_dated_day_lines_with_decimal_commas(jullov):
    assert _s(jullov, TIB, "2026-12-21") == [("15:00", "15:45", "no_stick")]
    assert _s(jullov, TIB, "2027-01-02") == [("12:00", "13:45", "with_stick")]
    assert _s(jullov, TIB, "2027-01-06") == []  # "Onsdag 6/1 Ingen Allmis på grund av Cup."
    assert _s(jullov, TIB, "2027-01-10") == [("10:00", "11:45", "no_stick")]
    # the weekly template takes over from week 2
    assert _s(jullov, TIB, "2027-01-11") == [("15:00", "15:45", "no_stick")]
    assert (jullov.halls[TIB].covers_from, jullov.halls[TIB].covers_to) == ("2026-12-21", "2027-01-16")


def test_day_line_date_or_holiday_outside_its_week_warns():
    r = a.parse(_page("<p>Vecka 52</p><p>Måndag 22/12 14.00–15.45 med klubba</p>"
                      "<p>Nyårsdagen 10.00–12.00 med klubba</p><p>Tisdag 14.00–15.45 utan klubba</p>"),
                JULLOV_TODAY)
    assert r.warnings == [
        "taby-hagernas-ishall: date does not match the week in 'Måndag 22/12 14.00–15.45 med klubba'",
        "taby-hagernas-ishall: date does not match the week in 'Nyårsdagen 10.00–12.00 med klubba'",
    ]
    assert [(x.date, x.start) for x in r.halls[HAG].sessions] == [("2026-12-22", "14:00")]
