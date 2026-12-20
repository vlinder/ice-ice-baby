from datetime import date

import pytest

from adapters import nynashamn_web as a
from adapters.common import ParseError
from conftest import FIXTURES

TODAY = date(2026, 11, 2)
H = "nynashamn-hll-arena"


def _raw():
    return {"page": (FIXTURES / "nynashamn_web.html").read_text(encoding="utf-8")}


@pytest.fixture(scope="module")
def result():
    return a.parse(_raw(), TODAY)


def _day(r, d):
    return [(s.start, s.end, s.stick) for s in r.halls[H].sessions if s.date == d]


def test_hall_and_covers(result):
    assert list(result.halls) == [H]
    assert (result.covers_from, result.covers_to) == ("2026-11-02", "2026-11-29")
    assert result.source_updated == "2026-10-30T16:00"
    assert result.warnings == []
    assert result.empty_reason is None
    assert len(result.halls[H].sessions) == 24


def test_split_sub_sessions(result):
    assert _day(result, "2026-11-02") == []
    assert _day(result, "2026-11-06") == [("15:00", "16:00", "no_stick"), ("16:00", "16:45", "with_stick")]
    assert _day(result, "2026-11-07") == [("18:00", "18:45", "no_stick"), ("18:45", "19:30", "with_stick")]
    assert _day(result, "2026-11-08") == [("10:00", "10:45", "no_stick"), ("10:45", "11:45", "with_stick")]


def test_cancelled_and_inconsistent_change_in_december():
    r = a.parse(_raw(), date(2026, 12, 1))
    assert (r.covers_from, r.covers_to) == ("2026-12-01", "2026-12-28")
    assert _day(r, "2026-12-11") == [("15:00", "16:00", "no_stick"), ("16:00", "16:45", "with_stick")]
    assert _day(r, "2026-12-12") == []  # inställd (hockeycup)
    # "Ny tid 8.30-12.00 (8.30-10.30 ..., 10.30-12.30 ...)": the shorter end wins, with a note
    assert _day(r, "2026-12-13") == [("08:30", "10:30", "no_stick"), ("10:30", "12:00", "with_stick")]
    notes = [x.note for x in r.halls[H].sessions if x.date == "2026-12-13"]
    assert notes == [None, "Motstridiga uppgifter, kan ha öppet till 12.30"]
    assert r.warnings == []
    assert _day(r, "2026-12-20") == [("10:00", "10:45", "no_stick"), ("10:45", "11:45", "with_stick")]


def test_cancellations_in_new_year():
    r = a.parse(_raw(), date(2027, 1, 15))
    assert _day(r, "2027-01-17") == []
    assert _day(r, "2027-02-05")
    assert _day(r, "2027-02-06") == [] and _day(r, "2027-02-07") == []
    assert r.warnings == []


def test_consistent_change_replaces_template():
    raw = _raw()
    raw["page"] = raw["page"].replace("10.30-12.30 – med", "10.30-12.00 – med")
    r = a.parse(raw, date(2026, 12, 1))
    s = [x for x in r.halls[H].sessions if x.date == "2026-12-13"]
    assert [(x.start, x.end, x.stick, x.changed) for x in s] == [
        ("08:30", "10:30", "no_stick", True), ("10:30", "12:00", "with_stick", True)]
    assert r.warnings == []


def test_season_start_and_end():
    r = a.parse(_raw(), date(2026, 8, 25))
    assert r.covers_from == "2026-09-11"
    assert min(s.date for s in r.halls[H].sessions) == "2026-09-11"
    early = a.parse(_raw(), date(2026, 8, 1))
    assert early.halls[H].sessions == [] and early.empty_reason
    late = a.parse(_raw(), date(2027, 4, 20))
    assert late.covers_to == "2027-04-30"
    over = a.parse(_raw(), date(2027, 5, 10))
    assert over.halls[H].sessions == [] and over.empty_reason


@pytest.mark.parametrize("text,expected", [
    ("15.00-16.45 (15.00-16.00 utan puck och klubba, 16.00 – 16.45 med puck och klubba).",
     [("15:00", "16:00", "no_stick", None), ("16:00", "16:45", "with_stick", None)]),
    ("10.00-11.45 (10.00 – 10.45 utan puck och klubba. 10.45 – 11.45 med puck och klubba)",
     [("10:00", "10:45", "no_stick", None), ("10:45", "11:45", "with_stick", None)]),
    ("12.00-13.00 med puck och klubba", [("12:00", "13:00", "with_stick", None)]),
    ("12.00-13.00 familjeåkning", [("12:00", "13:00", "unknown", "familjeåkning")]),
])
def test_split_sessions(text, expected):
    assert a.split_sessions(text) == expected


@pytest.mark.parametrize("text,expected", [
    # parts end later than the overall range: end at the overall end
    ("8.30-12.00 (8.30-10.30 – utan klubba och puck, 10.30-12.30 – med puck och klubba)",
     [("08:30", "10:30", "no_stick", None),
      ("10:30", "12:00", "with_stick", "Motstridiga uppgifter, kan ha öppet till 12.30")]),
    # overall range ends later than the parts: end at the parts' end
    ("8.30-13.00 (8.30-10.30 utan klubba, 10.30-12.30 med klubba)",
     [("08:30", "10:30", "no_stick", None),
      ("10:30", "12:30", "with_stick", "Motstridiga uppgifter, kan ha öppet till 13.00")]),
    # starts disagree: start at the later time
    ("8.00-12.00 (8.30-10.30 utan klubba, 10.30-12.00 med klubba)",
     [("08:30", "10:30", "no_stick", "Motstridiga uppgifter, kan öppna redan kl. 08.00"),
      ("10:30", "12:00", "with_stick", None)]),
    # a part that falls entirely outside the shorter span is dropped
    ("8.30-10.30 (8.30-10.30 utan klubba, 10.30-12.30 med klubba)",
     [("08:30", "10:30", "no_stick", "Motstridiga uppgifter, kan ha öppet till 12.30")]),
])
def test_conflicting_start_or_end_uses_the_shorter_span(text, expected):
    assert a.split_sessions(text) == expected


def test_gap_between_parts_is_kept():
    # the ice is resurfaced between the parts
    assert a.split_sessions("8.30-12.30 (8.30-10.00 utan klubba, 10.30-12.30 med klubba)") == [
        ("08:30", "10:00", "no_stick", None), ("10:30", "12:30", "with_stick", None)]


@pytest.mark.parametrize("text", [
    "8.30-12.30 (8.30-10.45 utan klubba, 10.30-12.30 med klubba)",   # parts overlap
    "13.00-14.00 (8.30-10.30 utan klubba, 10.30-12.30 med klubba)",  # no overlap with the overall range
])
def test_overlapping_parts_or_no_overlap_are_rejected(text):
    with pytest.raises(ValueError):
        a.split_sessions(text)


def test_typo_in_weekly_line_becomes_warning():
    raw = _raw()
    raw["page"] = raw["page"].replace("18.00-19.30 (18.00-18.45", "18.00-19.30 (18.00-18-45")
    r = a.parse(raw, TODAY)
    assert len(r.warnings) == 1 and "Lördagar" in r.warnings[0]
    assert _day(r, "2026-11-07") == []
    assert _day(r, "2026-11-08")


def test_layout_change_fails_loudly():
    raw = _raw()
    raw["page"] = raw["page"].replace("Tider för allmänhetens åkning säsongen", "Allmänhetens åkning")
    with pytest.raises(ParseError):
        a.parse(raw, TODAY)
    with pytest.raises(ParseError):
        a.parse({"page": "<html><body><p>Ny design!</p></body></html>"}, TODAY)


# The page on 2026-12-20: a jullov block with its own times (parts on the next line, with
# a gap for resurfacing), "Fredagar klockan …" weekly lines, holiday closures in a
# paragraph and cancelled dates under an h3.
JULLOV_TODAY = date(2026, 12, 20)


def _jullov_raw():
    return {"page": (FIXTURES / "nynashamn_web_jullov.html").read_text(encoding="utf-8")}


@pytest.fixture(scope="module")
def jullov():
    from pipeline.problems import apply_corrections
    raw, used, _ = apply_corrections("nynashamn-web", _jullov_raw(), [
        {"adapter": "nynashamn-web", "text": "nyårsfton", "read_as": "nyårsafton"}])
    assert used
    return a.parse(raw, JULLOV_TODAY)


def test_jullov_reads_cleanly(jullov):
    assert jullov.warnings == []
    assert (jullov.covers_from, jullov.covers_to) == ("2026-12-20", "2027-01-16")
    assert jullov.source_updated == "2026-12-18T18:36"


def test_jullov_times_with_a_gap_replace_the_weekly_ones(jullov):
    assert _day(jullov, "2026-12-21") == [("10:00", "13:00", "no_stick"), ("13:15", "15:00", "with_stick")]
    assert _day(jullov, "2027-01-07") == [("10:00", "13:00", "no_stick"), ("13:15", "15:00", "with_stick")]
    assert _day(jullov, "2027-01-08") == [("10:00", "13:00", "no_stick"), ("13:15", "16:45", "with_stick")]
    assert _day(jullov, "2027-01-10") == [("10:00", "10:45", "no_stick"), ("10:45", "11:45", "with_stick")]


def test_holidays_named_in_a_paragraph_are_closed(jullov):
    for d in ("2026-12-24", "2026-12-25", "2026-12-31", "2027-01-01"):
        assert _day(jullov, d) == [], d
    assert _day(jullov, "2026-12-26") == [("18:00", "18:45", "no_stick"), ("18:45", "19:30", "with_stick")]


def test_weekly_klockan_lines_after_jullov(jullov):
    assert _day(jullov, "2027-01-11") == []  # no Monday times in the season's schedule
    assert _day(jullov, "2027-01-15") == [("15:00", "16:00", "no_stick"), ("16:00", "16:45", "with_stick")]


def test_cancelled_dates_under_a_heading():
    r = a.parse(_jullov_raw(), date(2027, 1, 15))
    assert _day(r, "2027-01-16") and _day(r, "2027-01-17") == []
    assert _day(r, "2027-02-05")
    assert _day(r, "2027-02-06") == [] and _day(r, "2027-02-07") == []


def test_unknown_holiday_in_closure_list_warns():
    r = a.parse(_jullov_raw(), JULLOV_TODAY)
    assert r.warnings == ["nynashamn-hll-arena: unknown day 'nyårsfton' in "
                          "'Ishallen är stängd på julafton, juldagen, nyårsfton och nyårsdagen.'"]
    assert _day(r, "2026-12-24") == [] and _day(r, "2027-01-01") == []


@pytest.mark.parametrize("text,expected", [
    ("17 januari och 6-7 februari", {date(2027, 1, 17), date(2027, 2, 6), date(2027, 2, 7)}),
    ("24, 29 och 31 december är det stängt", {date(2026, 12, 24), date(2026, 12, 29), date(2026, 12, 31)}),
    ("stängd på julafton och trettondagen", {date(2026, 12, 24), date(2027, 1, 6)}),
])
def test_closed_dates(text, expected):
    warnings = []
    assert a._closed_dates(text, (2026, 2027), warnings) == expected
    assert warnings == []
