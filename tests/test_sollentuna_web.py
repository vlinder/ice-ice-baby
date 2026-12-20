from datetime import date

import pytest

from adapters import sollentuna_web as a
from adapters.common import ParseError
from conftest import FIXTURES

TODAY = date(2026, 11, 2)
A = "sollentuna-sollentunavallen-a-hallen"
B = "sollentuna-sollentunavallen-b-hallen"


@pytest.fixture(scope="module")
def result():
    raw = {"page": (FIXTURES / "sollentuna_web.html").read_text(encoding="utf-8")}
    return a.parse(raw, TODAY)


def _s(result, hid, day):
    return [(x.start, x.end, x.stick) for x in result.halls[hid].sessions if x.date == day]


def test_halls_and_meta(result):
    assert set(result.halls) == {A, B}
    assert result.halls[A].name == "Sollentunavallen" and result.halls[A].rink == "A-hallen"
    assert result.source_updated == "2026-10-29T00:00"
    assert result.warnings == []
    assert result.empty_reason is None


def test_covers_stops_at_last_listed_day(result):
    # Week 45 lists Monday–Friday only.
    assert (result.covers_from, result.covers_to) == ("2026-11-02", "2026-11-06")


def test_sessions(result):
    assert _s(result, B, "2026-11-02") == [("10:00", "12:30", "with_stick"), ("12:30", "14:45", "no_stick")]
    assert _s(result, B, "2026-11-05") == [("10:00", "12:30", "no_stick"), ("12:30", "14:45", "with_stick")]
    assert _s(result, A, "2026-11-06") == [("10:00", "12:00", "with_stick"), ("12:00", "14:45", "no_stick")]
    assert len(result.halls[A].sessions) == 2
    assert len(result.halls[B].sessions) == 6
    assert all(x.source_url == a.SOURCE_URL for x in result.halls[B].sessions)


def test_explicit_no_skating_day(result):
    # Tisdag: "Ingen allmänhetens åkning!"
    assert _s(result, A, "2026-11-03") == [] and _s(result, B, "2026-11-03") == []


def test_past_week_skipped(result):
    # Week 44 (höstlov) ended yesterday; its BUSSTER line must not warn.
    assert all(x.date >= "2026-11-02" for h in result.halls.values() for x in h.sessions)


def test_past_week_parsed_when_current(result):
    raw = {"page": (FIXTURES / "sollentuna_web.html").read_text(encoding="utf-8")}
    r = a.parse(raw, date(2026, 10, 29))
    assert (r.covers_from, r.covers_to) == ("2026-10-26", "2026-11-06")
    assert _s(r, A, "2026-10-26") == [("14:30", "17:30", "with_stick")]
    # Thursday: the BUSSTER block is skipped (with a warning), the public time kept.
    assert _s(r, A, "2026-10-29") == [("15:00", "17:45", "no_stick")]
    assert len(r.warnings) == 1 and "BUSSTER" in r.warnings[0]


def _page(body: str) -> dict:
    return {"page": f"""<html><body><main>
    <h2>Allmänhetens åkning på Sollentunavallen</h2>{body}
    <h2>Boka ishallarna och bandyplanen</h2><p>Ishall B kan bokas 1 oktober–8 mars.</p>
    </main></body></html>"""}


def test_typo_becomes_warning_and_unknown_wording_is_kept():
    r = a.parse(_page("""<h2>Vecka 45</h2><h3>Måndag</h3><ul>
        <li>A-hallen: klockan 15-30-17.50 - Med klubba.</li>
        <li>B-hallen: klockan 10.00-12.00 - Familjeåkning</li>
        <li>B-hallen: klockan 10.00-12.00 - Familjeåkning</li></ul>"""), TODAY)
    assert len(r.warnings) == 1 and "15-30-17.50" in r.warnings[0]
    s = r.halls[B].sessions
    assert [(x.date, x.start, x.end, x.stick, x.note) for x in s] == [
        ("2026-11-02", "10:00", "12:00", "unknown", "Familjeåkning")]
    assert (r.covers_from, r.covers_to) == ("2026-11-02", "2026-11-02")


def test_unexpected_line_warns():
    r = a.parse(_page("<h2>Vecka 45</h2><h3>Måndag</h3><ul><li>Se anslag i hallen</li></ul>"), TODAY)
    assert r.warnings and "Se anslag" in r.warnings[0]


def test_only_past_weeks_gives_past_covers():
    r = a.parse(_page("<h2>Vecka 44</h2><h3>Måndag</h3><ul><li>A-hallen: klockan 10-12 - Med klubba.</li></ul>"), TODAY)
    assert (r.covers_from, r.covers_to) == ("2026-10-26", "2026-10-26")
    assert all(not h.sessions for h in r.halls.values())


def test_layout_change_fails_loudly():
    with pytest.raises(ParseError):
        a.parse({"page": "<html><body><main><h2>Skridskor</h2></main></body></html>"}, TODAY)
    with pytest.raises(ParseError):
        a.parse(_page("<p>Tider kommer snart.</p>"), TODAY)
    with pytest.raises(ParseError):
        a.parse(_page("<h2>Vecka 45</h2><h3>Lucia</h3><ul><li>A-hallen: klockan 10-12</li></ul>"), TODAY)


# The page as revised later on 2026-11-02: the weekday list has no "Vecka" heading,
# so it is the standing weekly schedule.
def unlabelled():
    return (FIXTURES / "sollentuna_web_unlabelled.html").read_text(encoding="utf-8")


def test_weekly_schedule_is_expanded_like_other_weekly_schedules():
    r = a.parse({"page": unlabelled()}, date(2026, 11, 2))
    assert r.warnings == []
    assert (r.covers_from, r.covers_to) == ("2026-11-02", "2026-11-29")
    got = [(s.date, s.start, s.end, s.stick) for s in r.halls["sollentuna-sollentunavallen-a-hallen"].sessions]
    assert len(got) == 36  # 9 times a week, four weeks
    assert got[:2] == [("2026-11-02", "10:00", "12:30", "no_stick"), ("2026-11-02", "12:30", "14:45", "with_stick")]
    assert ("2026-11-11", "10:00", "11:30", "with_stick") in got
    assert not any(d in ("2026-11-07", "2026-11-08") for d, *_ in got)  # no weekend times listed
    assert r.halls["sollentuna-sollentunavallen-b-hallen"].sessions == []


def test_window_moves_with_today():
    r = a.parse({"page": unlabelled()}, date(2026, 11, 20))
    assert (r.covers_from, r.covers_to) == ("2026-11-20", "2026-12-17")
    assert min(s.date for s in r.halls["sollentuna-sollentunavallen-a-hallen"].sessions) == "2026-11-20"


def test_a_dated_week_replaces_the_weekly_schedule_for_that_week():
    week = ('<h2>Vecka 46:</h2><h3>Måndag</h3><ul><li>B-hallen: klockan 09.00-10.00 - Med klubba.</li></ul>'
            '<h3>Tisdag</h3><ul><li>Ingen allmänhetens åkning!</li></ul>')
    page = unlabelled().replace("<h2>Boka ishallarna", week + "<h2>Boka ishallarna", 1)
    assert page != unlabelled()
    r = a.parse({"page": page}, date(2026, 11, 2))
    a_hall = {s.date for s in r.halls["sollentuna-sollentunavallen-a-hallen"].sessions}
    b_hall = [(s.date, s.start) for s in r.halls["sollentuna-sollentunavallen-b-hallen"].sessions]
    # Monday and Tuesday of week 46 come from the dated list; the rest of the week is the weekly schedule.
    assert "2026-11-06" in a_hall and "2026-11-09" not in a_hall and "2026-11-10" not in a_hall
    assert "2026-11-11" in a_hall
    assert b_hall == [("2026-11-09", "09:00")]


BANDY = "sollentuna-sollentunavallen-bandyplanen"


def test_empty_heading_and_bandy_field():
    """The page from 27 Nov 2026: the weekly schedule starts with an empty <h3>&nbsp;</h3>,
    and lists "Bandyplan:" times next to A-hallen."""
    raw = {"page": (FIXTURES / "sollentuna_web_bandyplan.html").read_text(encoding="utf-8")}
    r = a.parse(raw, date(2026, 11, 27))
    assert r.warnings == []
    assert set(r.halls) == {A, B, BANDY}
    assert r.halls[BANDY].rink == "Bandyplanen"

    def day(hid, d):
        return [(s.start, s.end, s.stick) for s in r.halls[hid].sessions if s.date == d]
    assert day(A, "2026-11-27") == [("10:00", "12:00", "with_stick"), ("12:00", "14:45", "no_stick")]
    assert day(A, "2026-12-02") == [("10:00", "11:30", "with_stick")]
    assert day(BANDY, "2026-11-27") == [("11:00", "14:50", "unknown")]
    assert day(BANDY, "2026-11-28") == [("10:00", "12:00", "unknown")]
    assert day(BANDY, "2026-11-29") == [("09:00", "12:00", "unknown")]
    assert r.halls[B].sessions == []  # the page lists nothing for B-hallen


def test_bandyplanen_wording_in_a_dated_week():
    r = a.parse(_page("<h2>Vecka 45</h2><h3>\xa0</h3><h3>Måndag</h3><ul>"
                      "<li>Bandyplanen: klockan 09.00-14.50.</li></ul>"), TODAY)
    assert r.warnings == []
    assert [(s.date, s.start, s.end) for s in r.halls[BANDY].sessions] == [("2026-11-02", "09:00", "14:50")]


def test_info_line_becomes_a_note_and_joining_words_are_not_a_note():
    """The page from 5 Dec 2026: Saturday and Sunday list "Grillen tänds klockan 11.00" after
    the bandy field, and Saturday's bandy line is "klockan 10.00-12.00 och klockan 16.00-19.00"."""
    raw = {"page": (FIXTURES / "sollentuna_web_grill.html").read_text(encoding="utf-8")}
    r = a.parse(raw, date(2026, 12, 5))
    assert r.warnings == []

    def day(hid, d):
        return [(s.start, s.end, s.note) for s in r.halls[hid].sessions if s.date == d]
    grill = "Grillen tänds klockan 11.00"
    assert day(BANDY, "2026-12-05") == [("10:00", "12:00", grill), ("16:00", "19:00", None)]
    assert day(BANDY, "2026-12-06") == [("09:00", "17:00", grill)]
    assert day(A, "2026-12-05") == [("12:00", "13:45", None)]   # not open at 11.00
    assert day(BANDY, "2026-12-07") == [("09:00", "14:50", None)]


def _week(lines: str) -> dict:
    return _page(f"<h2>Vecka 45</h2><h3>Lördag</h3><ul>{lines}</ul>")


def test_info_line_without_an_open_session_goes_to_the_rink_above_it():
    r = a.parse(_week("<li>A-hallen: klockan 13.00-14.00 - Med klubba.</li>"
                      "<li>Bandyplan: klockan 15.00-16.00</li><li>Fika i kiosken klockan 09.00</li>"), TODAY)
    assert r.warnings == []
    assert [s.note for s in r.halls[BANDY].sessions] == ["Fika i kiosken klockan 09.00"]
    assert [s.note for s in r.halls[A].sessions] == [None]
    r = a.parse(_week("<li>A-hallen: klockan 13.00-14.00 - Med klubba.</li><li>Ta med hjälm</li>"), TODAY)
    assert [s.note for s in r.halls[A].sessions] == ["Ta med hjälm"]


def test_unlabelled_line_with_a_time_range_still_warns():
    r = a.parse(_week("<li>A-hallen: klockan 13.00-14.00 - Med klubba.</li><li>Extra tid 15.00-16.00</li>"), TODAY)
    assert len(r.warnings) == 1 and "unexpected line" in r.warnings[0]
    r = a.parse(_week("<li>Grillen tänds klockan 11.00</li>"), TODAY)  # nothing to attach it to
    assert len(r.warnings) == 1 and "no session" in r.warnings[0]


# The page on 2026-12-20: weeks as <h3> ("Vecka 51", "Julveckan, vecka 52"), days as <h4>
# with their date ("Fredag 18 december", "Lördag, 26 december").
def _jullov(today=date(2026, 12, 20)):
    return a.parse({"page": (FIXTURES / "sollentuna_web_jullov.html").read_text(encoding="utf-8")}, today)


def _day(r, hid, d):
    return [(s.start, s.end, s.stick) for s in r.halls[hid].sessions if s.date == d]


def test_weeks_as_h3_with_named_weeks_and_dated_days():
    r = _jullov()
    assert (r.covers_from, r.covers_to) == ("2026-12-14", "2027-01-10")
    assert _day(r, A, "2026-12-21") == [("13:00", "16:15", "with_stick")]   # Julveckan, vecka 52
    assert _day(r, A, "2026-12-26") == [("12:00", "14:15", "no_stick")]     # "Lördag, 26 december"
    assert _day(r, B, "2027-01-04") == [("08:00", "11:45", "with_stick")]   # Vecka 1
    assert _day(r, B, "2026-12-24") == [] and _day(r, A, "2026-12-24") == []
    assert _day(r, "sollentuna-sollentunavallen-bandyplanen", "2026-12-24") == [("09:00", "20:00", "unknown")]


def test_stray_label_and_missing_time_warn():
    r = _jullov()
    assert r.warnings == [
        "sollentuna-sollentunavallen-a-hallen 2026-12-29: could not read 'A-hallen: Mer info kommer!'",
        "2027-01-05: label outside a time line 'BUSSTER Skridskodisco'",
    ]


def test_day_heading_whose_date_does_not_match_the_week_is_skipped():
    page = (FIXTURES / "sollentuna_web_jullov.html").read_text(encoding="utf-8")
    page = page.replace("Måndag 21\u00a0december", "Måndag 22 december")  # the page has a no-break space
    r = a.parse({"page": page}, date(2026, 12, 20))
    assert "week of 2026-12-21: date does not match the week in 'Måndag 22 december'" in r.warnings
    assert _day(r, A, "2026-12-21") == []
