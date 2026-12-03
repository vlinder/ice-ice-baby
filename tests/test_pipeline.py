from pipeline.anomalies import compare_hall
from pipeline.validate import semantic_errors


def hall(sessions, cov=("2026-11-02", "2026-11-08"), status="ok"):
    return {"hall_id": "x", "status": status, "covers": {"from": cov[0], "to": cov[1]},
            "sessions": [{"date": d, "start": s, "end": e, "stick": "shared"} for d, s, e in sessions]}


def test_semantic_rules():
    assert semantic_errors(hall([("2026-11-02", "08:00", "09:00")])) == []
    assert semantic_errors(hall([("2026-11-02", "10:00", "09:00")]))
    assert semantic_errors(hall([("2026-11-02", "03:00", "04:00")]))
    assert semantic_errors(hall([("2026-11-03", "08:00", "09:00"), ("2026-11-02", "08:00", "09:00")]))


def test_drop_to_zero_is_flagged():
    old = hall([("2026-11-03", "08:00", "09:00"), ("2026-11-04", "08:00", "09:00")])
    assert compare_hall(old, hall([]), "2026-11-02")


def test_big_change_is_flagged_small_change_is_not():
    base = [("2026-11-0%d" % d, "08:00", "09:00") for d in range(3, 8)]
    old = hall(base)
    assert compare_hall(old, hall(base[:-1] + [("2026-11-07", "10:00", "11:00")]), "2026-11-02") == []
    assert compare_hall(old, hall([(d, "12:00", "13:00") for d, _, _ in base]), "2026-11-02")


def test_high_share_of_few_changed_sessions_is_not_flagged():
    # 1 added, 2 removed out of 4: 75 % changed, but only 3 sessions.
    old = hall([("2026-11-03", "08:00", "09:00"), ("2026-11-04", "08:00", "09:00"), ("2026-11-05", "08:00", "09:00")])
    new = hall([("2026-11-03", "08:00", "09:00"), ("2026-11-06", "08:00", "09:00")])
    assert compare_hall(old, new, "2026-11-02") == []


def test_week_rollover_is_not_flagged():
    old = hall([("2026-10-27", "08:00", "09:00")], cov=("2026-10-26", "2026-11-01"))
    new = hall([("2026-11-03", "08:00", "09:00")], cov=("2026-11-02", "2026-11-08"))
    assert compare_hall(old, new, "2026-11-02") == []


def test_zero_sessions_is_not_flagged_when_the_source_says_it_is_empty(tmp_path, monkeypatch):
    import json

    from pipeline import anomalies

    halls = tmp_path / "halls"
    halls.mkdir()
    (halls / "x.json").write_text(json.dumps({**hall([]), "adapter": "a"}))
    sources = tmp_path / "sources.json"
    monkeypatch.setattr(anomalies, "HALLS_DIR", halls)
    monkeypatch.setattr(anomalies, "SOURCES_FILE", sources)
    monkeypatch.setattr(anomalies, "ROOT", tmp_path)
    monkeypatch.setattr(anomalies, "CONFIG_FILE", tmp_path / "config.json")
    (tmp_path / "config.json").write_text(json.dumps({"halls": {"x": {}}}))

    def review(src):
        sources.write_text(json.dumps([{"adapter": "a", "status": "ok", **src}]))
        anomalies.main(["--today", "2026-11-02"])
        return json.loads((tmp_path / "anomalies.json").read_text())["review"]

    assert any("zero sessions" in r for r in review({}))
    assert not any("zero sessions" in r for r in review({"empty_reason": "closed for the season"}))


class FakeAdapter:
    NAME = "fake"
    MUNICIPALITY = "Fakeby"
    SOURCE_URL = "https://example.com/"
    fail = False

    def fetch(self):
        return {"page": "<html></html>"}

    def parse(self, raw, today):
        from adapters.common import AdapterResult, HallResult, Session
        if self.fail:
            raise ValueError("layout changed")
        s = Session("2026-11-03", "08:00", "09:00", "shared", self.SOURCE_URL)
        return AdapterResult("2026-11-02", "2026-11-08", None, {"fake-hall": HallResult("fake-hall", "Hall", None, [s])})


def _use_tmp_data(tmp_path, monkeypatch):
    from pipeline import run
    halls = tmp_path / "halls"
    halls.mkdir()
    monkeypatch.setattr(run, "HALLS_DIR", halls)
    monkeypatch.setattr(run, "SOURCES_FILE", tmp_path / "sources.json")
    return run, halls / "fake-hall.json"


def test_unchanged_schedule_leaves_the_hall_file_untouched(tmp_path, monkeypatch):
    from datetime import date
    run, path = _use_tmp_data(tmp_path, monkeypatch)
    a = FakeAdapter()
    src = run.run_adapter(a, date(2026, 11, 2), "2026-11-02T06:17:00+01:00")
    first = path.read_bytes()
    src2 = run.run_adapter(a, date(2026, 11, 2), "2026-11-02T12:17:00+01:00")
    assert path.read_bytes() == first
    assert b"fetched_at" not in first and b"last_attempt_at" not in first
    # The run times are kept on the source instead.
    assert src["fetched_at"] == "2026-11-02T06:17:00+01:00"
    assert src2["fetched_at"] == src2["last_attempt_at"] == "2026-11-02T12:17:00+01:00"


def test_failed_source_marks_halls_stale_and_keeps_the_last_good_fetch_time(tmp_path, monkeypatch):
    import json
    from datetime import date
    run, path = _use_tmp_data(tmp_path, monkeypatch)
    a = FakeAdapter()
    good = run.run_adapter(a, date(2026, 11, 2), "2026-11-02T06:17:00+01:00")
    run.SOURCES_FILE.write_text(json.dumps([good]))
    a.fail = True
    src = run.run_adapter(a, date(2026, 11, 2), "2026-11-02T12:17:00+01:00")
    hall = json.loads(path.read_text())
    assert hall["status"] == "stale" and len(hall["sessions"]) == 1
    assert src["status"] == "error"
    assert src["fetched_at"] == "2026-11-02T06:17:00+01:00"
    assert src["last_attempt_at"] == "2026-11-02T12:17:00+01:00"
    # A hall that never had good data stays "error".
    path.write_text(json.dumps({**hall, "status": "error"}))
    run.run_adapter(a, date(2026, 11, 2), "2026-11-02T16:17:00+01:00")
    assert json.loads(path.read_text())["status"] == "error"


class RenamingAdapter(FakeAdapter):
    """A source that calls the same rink "Halvmånar" one week and "Halvcirklar" the next."""
    NAME = "renaming"

    def parse(self, raw, today):
        from adapters.common import AdapterResult, HallResult, Session
        s1 = Session("2026-11-03", "08:00", "09:00", "no_stick", self.SOURCE_URL)
        s2 = Session("2026-11-10", "08:00", "09:00", "no_stick", self.SOURCE_URL)
        return AdapterResult("2026-11-02", "2026-11-15", None, {
            "x-halvmanar": HallResult("x-halvmanar", "X", "Halvmånar", [s1]),
            "x-halvcirklar": HallResult("x-halvcirklar", "X", "Halvcirklar", [s2]),
        }, warnings=["x-halvcirklar: could not read 'Onsdag: ?'"])


def test_aliases_file_sessions_and_problems_under_one_hall(tmp_path, monkeypatch):
    import json
    from datetime import date
    run, _ = _use_tmp_data(tmp_path, monkeypatch)
    halls = run.HALLS_DIR
    # A file left under an id that has since become an alias is removed.
    (halls / "x-halvcirklar.json").write_text(json.dumps({"hall_id": "x-halvcirklar", "adapter": "renaming"}))
    aliases = {"x-halvmanar": "x-uteisen-halvmanar", "x-halvcirklar": "x-uteisen-halvmanar"}
    run.run_adapter(RenamingAdapter(), date(2026, 11, 2), "2026-11-02T06:17:00+01:00", aliases=aliases)
    assert sorted(p.name for p in halls.iterdir()) == ["x-uteisen-halvmanar.json"]
    d = json.loads((halls / "x-uteisen-halvmanar.json").read_text())
    assert [s["date"] for s in d["sessions"]] == ["2026-11-03", "2026-11-10"]
    assert d["covers"] == {"from": "2026-11-02", "to": "2026-11-15"}
    assert [p["hall_id"] for p in d["problems"]] == ["x-uteisen-halvmanar"]


def test_aliases_in_config_must_be_unambiguous(tmp_path):
    import json

    import pytest

    from pipeline.run import load_aliases
    cfg = tmp_path / "halls.json"
    cfg.write_text(json.dumps({"halls": {"a": {"aliases": ["b"]}, "b": {}}}))
    with pytest.raises(ValueError):
        load_aliases(cfg)
    cfg.write_text(json.dumps({"halls": {"a": {"aliases": ["c"]}, "b": {"aliases": ["c"]}}}))
    with pytest.raises(ValueError):
        load_aliases(cfg)
    cfg.write_text(json.dumps({"halls": {"a": {"aliases": ["c", "d"]}, "b": {}}}))
    assert load_aliases(cfg) == {"c": "a", "d": "a"}


def test_real_config_aliases_load():
    from pipeline.run import load_aliases
    aliases = load_aliases()
    assert aliases["stockholm-ostermalms-idrottsplats-rundbana-och-innerplan"] == "stockholm-ostermalms-idrottsplats-uteisen-rundbana"


def test_index_changed_at_follows_the_hall_file_contents(tmp_path, monkeypatch):
    import json

    from pipeline import build_index, validate
    halls = tmp_path / "halls"
    halls.mkdir()
    for mod in (build_index, validate):
        monkeypatch.setattr(mod, "HALLS_DIR", halls)
        monkeypatch.setattr(mod, "INDEX_FILE", tmp_path / "index.json")
    monkeypatch.setattr(build_index, "SOURCES_FILE", tmp_path / "sources.json")
    monkeypatch.setattr(build_index, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(validate, "DATA", tmp_path)
    for mod in (build_index, validate):
        monkeypatch.setattr(mod, "MANIFEST_FILE", tmp_path / "manifest.json")
    (tmp_path / "config.json").write_text(json.dumps({"halls": {}}))
    (tmp_path / "sources.json").write_text("[]")
    for hid in ("a", "b"):
        (halls / f"{hid}.json").write_text(json.dumps({**hall([("2026-11-03", "08:00", "09:00")]),
                                                      "hall_id": hid, "adapter": "x"}))
    clock = iter(["2026-11-02T06:00:00+01:00", "2026-11-02T12:00:00+01:00", "2026-11-02T17:00:00+01:00"])
    monkeypatch.setattr(build_index, "now_local", lambda: type("T", (), {"isoformat": lambda self, t=next(clock): t})())

    def build():
        build_index.main()
        return {h["id"]: (h["version"], h["changed_at"]) for h in json.loads((tmp_path / "index.json").read_text())["halls"]}

    first = build()
    assert first["a"][1] == first["b"][1] == "2026-11-02T06:00:00+01:00"
    assert first["a"][0] == build_index.file_version(halls / "a.json")
    second = build()  # nothing changed: versions and times carry over
    assert second == first
    (halls / "b.json").write_text((halls / "b.json").read_text().replace("09:00", "09:30"))
    third = build()
    assert third["a"] == first["a"]
    assert third["b"][0] != first["b"][0] and third["b"][1] == "2026-11-02T17:00:00+01:00"


def test_validate_rejects_a_stale_version(tmp_path, monkeypatch, capsys):
    import json

    from pipeline import build_index, validate
    halls = tmp_path / "halls"
    halls.mkdir()
    for mod in (build_index, validate):
        monkeypatch.setattr(mod, "HALLS_DIR", halls)
        monkeypatch.setattr(mod, "INDEX_FILE", tmp_path / "index.json")
    monkeypatch.setattr(build_index, "SOURCES_FILE", tmp_path / "sources.json")
    monkeypatch.setattr(build_index, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(validate, "DATA", tmp_path)
    for mod in (build_index, validate):
        monkeypatch.setattr(mod, "MANIFEST_FILE", tmp_path / "manifest.json")
    (tmp_path / "config.json").write_text(json.dumps({"halls": {}}))
    (tmp_path / "sources.json").write_text("[]")
    (halls / "a.json").write_text(json.dumps({**hall([("2026-11-03", "08:00", "09:00")]), "spec_version": 2,
                                              "hall_id": "a", "adapter": "x", "error": None}))
    build_index.main()
    validate.main()
    assert "does not match the file" not in capsys.readouterr().err
    (halls / "a.json").write_text((halls / "a.json").read_text().replace("09:00", "09:30"))
    assert validate.main() == 1  # the file changed but index.json was not rebuilt
    assert "version" in capsys.readouterr().err


def test_adjacent_sessions_with_the_same_settings_are_merged():
    from pipeline.run import merge_adjacent
    url = "https://example.com/"
    def s(d, a, b, stick="shared", **kw):
        return {"date": d, "start": a, "end": b, "stick": stick, "source_url": url, "note": None, **kw}
    sessions = [
        s("2026-11-03", "13:30", "14:45"), s("2026-11-03", "14:45", "16:00"), s("2026-11-03", "16:00", "17:00"),
        # different stick rule, a gap, another day, a different note: kept apart
        s("2026-11-04", "10:00", "11:00"), s("2026-11-04", "11:00", "12:00", stick="no_stick"),
        s("2026-11-04", "12:15", "13:00", stick="no_stick"),
        s("2026-11-05", "10:00", "11:00", note="Disco"), s("2026-11-05", "11:00", "12:00"),
    ]
    assert [(x["date"], x["start"], x["end"]) for x in merge_adjacent(sessions)] == [
        ("2026-11-03", "13:30", "17:00"),
        ("2026-11-04", "10:00", "11:00"), ("2026-11-04", "11:00", "12:00"), ("2026-11-04", "12:15", "13:00"),
        ("2026-11-05", "10:00", "11:00"), ("2026-11-05", "11:00", "12:00"),
    ]


def test_moved_follows_aliases_parts_and_previous_ids_to_the_end():
    from pipeline.build_index import moved_ids
    config = {
        "ice": {"parts": [{"name": "oval", "ids": ["oval", "oval-old-wording"]}, {"name": "ends", "ids": ["ends"]}]},
        "oval": {},  # a configured hall that is no longer published, now a part of "ice"
        "hall-b": {"aliases": ["hall-b-typo"], "previous_ids": ["hall-a"]},
        "hall-a": {"previous_ids": ["hall-0"]},  # hall-0 -> hall-a -> hall-b
        "gone": {"previous_ids": ["older-gone"]},  # not published: no pointer to nothing
    }
    moved = moved_ids(config, current={"ice", "hall-b"})
    assert moved == {"ends": "ice", "hall-0": "hall-b", "hall-a": "hall-b", "hall-b-typo": "hall-b",
                     "oval": "ice", "oval-old-wording": "ice"}


def test_moved_never_points_from_a_current_hall():
    from pipeline.build_index import moved_ids
    assert moved_ids({"b": {"previous_ids": ["a"]}}, current={"a", "b"}) == {}


def _manifest_env(tmp_path, monkeypatch, versions):
    import json

    from pipeline import validate
    monkeypatch.setattr(validate, "MANIFEST_FILE", tmp_path / "manifest.json")
    (tmp_path / "manifest.json").write_text(json.dumps({
        "manifest_version": 1, "versions": versions, "min_app_version": {}, "notice": None}))
    (tmp_path / "index.json").write_text(json.dumps({"spec_version": 2}))
    (tmp_path / "v3").mkdir(exist_ok=True)
    (tmp_path / "v3" / "index.json").write_text(json.dumps({"spec_version": 3}))
    return validate


def test_manifest_must_point_at_published_indexes(tmp_path, monkeypatch):
    v2 = {"index": "index.json", "status": "current", "sunset": None}
    validate = _manifest_env(tmp_path, monkeypatch, {"2": v2})
    assert validate.manifest_errors() == []
    validate = _manifest_env(tmp_path, monkeypatch, {
        "2": {**v2, "status": "deprecated", "sunset": "2027-06-01"},
        "3": {"index": "v3/index.json", "status": "current", "sunset": None}})
    assert validate.manifest_errors() == []
    # missing file, wrong major, two current versions, our own version not listed
    validate = _manifest_env(tmp_path, monkeypatch, {"2": {**v2, "index": "v2/index.json"}})
    assert any("missing" in e for e in validate.manifest_errors())
    validate = _manifest_env(tmp_path, monkeypatch, {"2": {**v2, "index": "v3/index.json"}})
    assert any("not spec_version 2" in e for e in validate.manifest_errors())
    validate = _manifest_env(tmp_path, monkeypatch, {
        "2": v2, "3": {"index": "v3/index.json", "status": "current", "sunset": None}})
    assert any("exactly one" in e for e in validate.manifest_errors())
    validate = _manifest_env(tmp_path, monkeypatch, {"3": {"index": "v3/index.json", "status": "current", "sunset": None}})
    assert any("does not list version 2" in e for e in validate.manifest_errors())


def test_moved_errors():
    from pipeline.validate import moved_errors
    index = {"halls": [{"id": "a"}, {"id": "b"}]}
    assert moved_errors({**index, "moved": {"old": "a"}}) == []
    assert moved_errors({**index, "moved": {"b": "a"}})       # a current hall is never "moved"
    assert moved_errors({**index, "moved": {"old": "nope"}})  # points to nothing


def test_published_manifest_matches_its_config():
    import json

    from pipeline.paths import MANIFEST_CONFIG, MANIFEST_FILE
    cfg, pub = json.loads(MANIFEST_CONFIG.read_text()), json.loads(MANIFEST_FILE.read_text())
    assert {k: pub[k] for k in ("versions", "min_app_version", "notice")} == \
        {k: cfg.get(k) for k in ("versions", "min_app_version", "notice")}


def test_only_flagged_halls_are_held_back(tmp_path, monkeypatch):
    """A suspicious hall keeps its published file; the others publish; the review data has it all."""
    import json
    import subprocess

    from pipeline import anomalies, build_index, hold, validate
    halls = tmp_path / "public" / "data" / "halls"
    halls.mkdir(parents=True)
    index = tmp_path / "public" / "data" / "index.json"
    config = tmp_path / "config.json"
    sources = tmp_path / "public" / "data" / "sources.json"
    for mod, attrs in ((build_index, ("HALLS_DIR", "INDEX_FILE", "SOURCES_FILE", "CONFIG_FILE", "MANIFEST_FILE")),
                       (validate, ("HALLS_DIR", "INDEX_FILE", "DATA", "MANIFEST_FILE")),
                       (anomalies, ("HALLS_DIR", "SOURCES_FILE", "CONFIG_FILE", "ROOT")),
                       (hold, ("HALLS_DIR", "INDEX_FILE", "ROOT"))):
        for a in attrs:
            monkeypatch.setattr(mod, a, {"HALLS_DIR": halls, "INDEX_FILE": index, "SOURCES_FILE": sources,
                                         "CONFIG_FILE": config, "MANIFEST_FILE": index.parent / "manifest.json",
                                         "DATA": index.parent, "ROOT": tmp_path}[a])
    clock = iter(f"2026-11-02T{h:02}:00:00+01:00" for h in range(6, 24))
    monkeypatch.setattr(build_index, "now_local", lambda: type("T", (), {"isoformat": lambda self, t=None: next(clock)})())
    config.write_text(json.dumps({"halls": {"a": {}, "b": {}}}))
    sources.write_text(json.dumps([{"adapter": "x", "municipality": "X", "source_url": "https://example.com/",
                                    "status": "ok", "last_attempt_at": "2026-11-02T06:00:00+01:00",
                                    "fetched_at": "2026-11-02T06:00:00+01:00"}]))
    week = [(f"2026-11-0{d}", "08:00", "09:00") for d in range(3, 9)]

    def write(hid, sessions):
        data = {**hall(sessions), "spec_version": 2, "hall_id": hid, "adapter": "x", "error": None}
        for s in data["sessions"]:
            s["source_url"] = "https://example.com/"
        (halls / f"{hid}.json").write_text(json.dumps(data, indent=2))

    def git(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    def entries():
        return {h["id"]: h for h in json.loads(index.read_text())["halls"]}

    write("a", week)
    write("b", week)
    build_index.main()
    git("init", "-q")
    git("-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "published")
    published = entries()
    published_b = (halls / "b.json").read_bytes()

    write("a", week[:-1])  # one session gone: normal
    write("b", [])         # every session gone: suspicious
    write("c", week)       # a new hall: suspicious
    build_index.main()
    assert anomalies.main(["--today", "2026-11-02"]) == 3
    assert json.loads((tmp_path / "anomalies.json").read_text())["held"] == ["b", "c"]

    stash = tmp_path / "stash"
    hold.main(["--stash", str(stash)])
    assert validate.main() == 0
    assert (halls / "b.json").read_bytes() == published_b
    assert not (halls / "c.json").exists()
    now = entries()
    assert set(now) == {"a", "b"}
    assert now["a"]["version"] != published["a"]["version"] and "held_since" not in now["a"]
    assert (now["b"]["version"], now["b"]["changed_at"]) == (published["b"]["version"], published["b"]["changed_at"])
    held_since = now["b"]["held_since"]
    git("-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "published, b held")

    hold.main(["--restore", str(stash)])  # the review branch
    assert validate.main() == 0
    review = entries()
    assert set(review) == {"a", "b", "c"} and not any("held_since" in h for h in review.values())
    assert json.loads((halls / "b.json").read_text())["sessions"] == []

    # The next run still finds b suspicious: the hold keeps its start time.
    git("checkout", "-q", "--", ".")
    git("clean", "-qfd", "public")
    write("b", [])
    build_index.main()
    anomalies.main(["--today", "2026-11-02"])
    hold.main(["--stash", str(tmp_path / "stash2")])
    assert entries()["b"]["held_since"] == held_since
