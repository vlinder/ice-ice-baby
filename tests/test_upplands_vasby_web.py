from datetime import date

import pytest

from adapters import upplands_vasby_web as a
from adapters.common import ParseError
from conftest import FIXTURES

TODAY = date(2026, 11, 2)
HID = "upplands-vasby-vilundaparkens-ishall-b"


@pytest.fixture(scope="module")
def result():
    raw = {"page": (FIXTURES / "upplands_vasby_web.html").read_text(encoding="utf-8")}
    return a.parse(raw, TODAY)


def test_covers_and_updated(result):
    assert (result.covers_from, result.covers_to) == ("2026-11-02", "2026-11-29")
    assert result.source_updated == "2026-10-27T00:00"
    assert result.warnings == []


def test_one_hall(result):
    assert list(result.halls) == [HID]
    assert result.halls[HID].rink == "Ishall B"
    assert len(result.halls[HID].sessions) == 28  # 7 slots x 4 weeks


def _day(result, d):
    return [(x.start, x.end, x.stick) for x in result.halls[HID].sessions if x.date == d]


def test_specific_sessions(result):
    assert _day(result, "2026-11-02") == [("14:00", "15:45", "with_stick")]   # Monday
    assert _day(result, "2026-11-03") == [("12:00", "15:45", "no_stick")]     # Tuesday
    assert _day(result, "2026-11-07") == [("11:00", "13:45", "no_stick"),     # Saturday x2
                                          ("18:30", "20:45", "with_stick")]
    assert _day(result, "2026-11-29") == [("11:00", "13:45", "no_stick")]     # Sunday


def test_friday_closed(result):
    assert _day(result, "2026-11-06") == []
    assert _day(result, "2026-11-13") == []


def _page(caption: str, rows: str, extra: str = "") -> dict:
    return {"page": f"""<html><body><main><table><caption>{caption}</caption>
    <thead><tr><th>Dag</th><th>Tid</th><th>Klubba</th></tr></thead>
    <tbody>{rows}</tbody></table>{extra}</main></body></html>"""}


def test_season_start_in_future_and_end_week():
    r = a.parse(_page("Allmänhetens åkning (Ishall B), från vecka 46 till vecka 47",
                      "<tr><td>Måndag</td><td>14.00-15.45</td><td>Klubba tillåten</td></tr>"), TODAY)
    assert (r.covers_from, r.covers_to) == ("2026-11-09", "2026-11-22")
    assert [x.date for x in r.halls[HID].sessions] == ["2026-11-09", "2026-11-16"]


def test_unknown_stick_and_bad_time_and_other_rink():
    r = a.parse(_page("Allmänhetens åkning (Ishall A), från vecka 44",
                      "<tr><td>Måndag</td><td>14.00-15.45</td><td>Puckfri zon</td></tr>"
                      "<tr><td>Tisdag</td><td>15-30-17.50</td><td>Klubba tillåten</td></tr>"
                      "<tr><td>Onsdag</td><td>Se anslag</td><td></td></tr>"), TODAY)
    s = r.halls["upplands-vasby-vilundaparkens-ishall-a"].sessions
    assert {(x.stick, x.note) for x in s} == {("unknown", "Puckfri zon")}
    assert len(r.warnings) == 2


def test_extra_text_with_closure_is_a_warning():
    r = a.parse(_page("Allmänhetens åkning (Ishall B), från vecka 44",
                      "<tr><td>Måndag</td><td>14.00-15.45</td><td>Klubba tillåten</td></tr>",
                      "<p>Julafton och juldagen stängt.</p><table><tr><td>Jullov</td></tr></table>"), TODAY)
    assert len(r.warnings) == 2


def test_unknown_period_fails():
    with pytest.raises(ParseError):
        a.parse(_page("Allmänhetens åkning (Ishall B), 2–29 november",
                      "<tr><td>Måndag</td><td>14.00-15.45</td><td>Klubba tillåten</td></tr>"), TODAY)


def test_layout_change_fails_loudly():
    with pytest.raises(ParseError):
        a.parse({"page": "<html><body><main><p>Ny design!</p></main></body></html>"}, TODAY)
    with pytest.raises(ParseError):  # headers changed
        a.parse({"page": """<main><table><caption>Allmänhetens åkning (Ishall B)</caption>
            <thead><tr><th>Dag</th><th>Tid</th></tr></thead><tbody><tr><td>Måndag</td><td>14-15</td></tr></tbody>
            </table></main>"""}, TODAY)


def test_holiday_week_tables():
    """The page from 3 Dec 2026: the weekly table plus one table per Christmas week
    ("under jullovet vecka 52", "… vecka 53", "… vecka 1 2027")."""
    raw = {"page": (FIXTURES / "upplands_vasby_web_jullov.html").read_text(encoding="utf-8")}
    r = a.parse(raw, date(2026, 12, 4))
    assert r.warnings == []
    assert (r.covers_from, r.covers_to) == ("2026-12-04", "2027-01-10")  # the three weeks follow on
    assert _day(r, "2026-12-14") == [("14:00", "15:45", "with_stick")]   # weekly template
    assert _day(r, "2026-12-21") == [("12:00", "15:45", "with_stick")]   # week 52 table
    assert _day(r, "2026-12-24") == _day(r, "2026-12-25") == []           # Stängt (Julafton, …)
    assert _day(r, "2026-12-26") == [("12:00", "15:45", "with_stick"), ("18:30", "20:45", "with_stick")]
    assert _day(r, "2026-12-31") == _day(r, "2027-01-01") == []           # week 53: Nyårsafton/-dagen
    assert _day(r, "2027-01-07") == [("12:00", "15:45", "no_stick")]      # week 1 2027
    assert _day(r, "2027-01-08") == []                                     # "Stängt för allmänheten"
    later = a.parse(raw, date(2026, 12, 20))
    assert _day(later, "2027-01-11") == [("14:00", "15:45", "with_stick")]  # back to the template


WEEKLY = "<tr><td>Måndag</td><td>14.00-15.45</td><td>Klubba tillåten</td></tr>"


def _two_tables(week_caption: str, week_rows: str) -> dict:
    page = _page("Allmänhetens åkning (Ishall B), från vecka 44", WEEKLY)["page"]
    return {"page": page.replace("</main>", f"""<table><caption>{week_caption}</caption>
    <thead><tr><th>Dag</th><th>Tid</th><th>Klubba</th></tr></thead>
    <tbody>{week_rows}</tbody></table></main>""")}


def test_one_week_table_after_a_gap_waits_and_past_week_is_ignored():
    rows = "<tr><td>Måndag</td><td>10.00-11.00</td><td>Klubba ej tillåten</td></tr>"
    r = a.parse(_two_tables("Allmänhetens åkning (Ishall B), under sportlovet vecka 9", rows), TODAY)
    assert r.warnings == [] and r.covers_to == "2026-11-29"    # week 9 is not next to what is covered
    assert not [x for x in r.halls[HID].sessions if x.date >= "2027-03-01"]
    r = a.parse(_two_tables("Allmänhetens åkning (Ishall B), under höstlovet vecka 44", rows), date(2026, 11, 9))
    assert _day(r, "2026-11-09") == [("14:00", "15:45", "with_stick")]  # week 44 is over: template


def test_one_week_caption_with_stray_numbers_fails():
    with pytest.raises(ParseError):
        a.parse(_two_tables("Allmänhetens åkning (Ishall B), vecka 52 och 53", WEEKLY), TODAY)


# The page on 2026-12-20: the weekly table's caption is a week range ("vecka 44–51"),
# followed by one-week tables for the Christmas holiday.
def _range(today):
    return a.parse({"page": (FIXTURES / "upplands_vasby_web_week_range.html").read_text(encoding="utf-8")}, today)


def test_week_range_caption_is_a_weekly_template_for_those_weeks():
    r = _range(date(2026, 12, 14))
    assert r.warnings == []
    assert (r.covers_from, r.covers_to) == ("2026-12-14", "2027-01-10")
    s = [(x.date, x.start, x.end, x.stick) for x in r.halls[HID].sessions]
    assert ("2026-12-14", "14:00", "15:45", "with_stick") in s        # week 51: weekly template
    assert ("2026-12-21", "12:00", "15:45", "with_stick") in s        # week 52: jullov table
    assert not any(d in ("2026-12-24", "2026-12-25", "2027-01-01", "2027-01-08") for d, *_ in s)


@pytest.mark.parametrize("caption,expected", [
    ("Allmänhetens åkning (Ishall B), vecka 44–51", (date(2026, 10, 26), date(2026, 12, 20))),
    ("Allmänhetens åkning (Ishall B), vecka 2 - vecka 10", (date(2027, 1, 11), date(2027, 3, 14))),
    ("Allmänhetens åkning (Ishall B), v. 50-2", (date(2026, 12, 7), date(2027, 1, 17))),
])
def test_week_range_captions(caption, expected):
    assert a._season(caption, date(2026, 12, 1)) == expected
    assert a._one_week(caption, date(2026, 12, 1)) is None


def test_rink_named_in_the_text_when_captions_leave_it_out():
    # 2026-12-26: "Allmänhetens åkning vecka 44–51" + "Allmänhetens åkning sker i ishall B (tälthallen)."
    page = (FIXTURES / "upplands_vasby_web_no_rink_caption.html").read_text(encoding="utf-8")
    r = a.parse({"page": page}, date(2026, 12, 26))
    assert list(r.halls) == [HID]
    assert r.warnings == []  # the week 44–51 template is over, which is not a problem
    s = [(x.date, x.start, x.end, x.stick) for x in r.halls[HID].sessions]
    assert ("2026-12-28", "12:00", "15:45", "with_stick") in s
    assert not any(d in ("2026-12-31", "2027-01-01", "2027-01-08") for d, *_ in s)
    with pytest.raises(ParseError):
        a.parse({"page": page.replace("sker i ishall B", "sker i tälthallen")}, date(2026, 12, 26))
