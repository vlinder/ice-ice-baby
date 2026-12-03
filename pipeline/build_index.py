"""Merge curated hall metadata with the generated schedule files into index.json.

Each hall entry carries the hall file's `version` (a hash of its bytes) and `changed_at`
(when those bytes last changed), so the site only fetches hall files that changed.
`changed_at` is carried over from the previous index.json while the version is the same.

A hall whose new data is held back for review (pipeline.hold) keeps its published file and
gets `held_since`: when the hold started, carried over while it lasts. The site treats a
hall held for long as possibly outdated, since its source's `fetched_at` keeps moving.

`moved` maps hall ids that no longer exist to the hall that replaced them, so clients that
store hall ids (favourites in the app) can follow a rename or a merge. It is built from the
config: "aliases", the ids under "parts", and "previous_ids".

Also writes manifest.json, the entry point that tells clients which data versions exist
(from config/manifest.json).
"""
from __future__ import annotations

import hashlib
import sys

from adapters.common import now_local

from .paths import (
    CONFIG_FILE, HALLS_DIR, INDEX_FILE, MANIFEST_CONFIG, MANIFEST_FILE, MANIFEST_VERSION, SOURCES_FILE,
    SPEC_VERSION, read_json, write_json,
)


def file_version(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def _previous_versions() -> dict[str, tuple[str, str]]:
    """hall id -> (version, changed_at) from the index.json being replaced."""
    if not INDEX_FILE.exists():
        return {}
    try:
        old = read_json(INDEX_FILE)
    except ValueError:
        return {}
    return {h["id"]: (h["version"], h["changed_at"]) for h in old.get("halls", [])
            if h.get("version") and h.get("changed_at")}


def _previous_held() -> dict[str, str]:
    """hall id -> held_since from the index.json being replaced."""
    if not INDEX_FILE.exists():
        return {}
    try:
        old = read_json(INDEX_FILE)
    except ValueError:
        return {}
    return {h["id"]: h["held_since"] for h in old.get("halls", []) if h.get("held_since")}


def old_ids(meta: dict) -> list[str]:
    """Hall ids a configured hall has replaced: its aliases, its parts' ids, previous_ids."""
    ids = list(meta.get("aliases", [])) + list(meta.get("previous_ids", []))
    for part in meta.get("parts", []):
        ids += part.get("ids", [])
    return ids


def moved_ids(config: dict, current: set[str]) -> dict[str, str]:
    """old hall id -> the current hall that replaced it, following renames to the end.

    Ids that are halls themselves are left out (an id is never reused), and so are entries
    whose final hall is not published, so a client never gets a pointer to nothing."""
    direct = {}
    for hid, meta in config.items():
        for old in old_ids(meta):
            if old != hid:
                direct[old] = hid
    out = {}
    for old, new in direct.items():
        seen = {old}
        while new in direct and new not in current and new not in seen:
            seen.add(new)
            new = direct[new]
        if old not in current and new in current:
            out[old] = new
    return dict(sorted(out.items()))


def write_manifest() -> None:
    m = read_json(MANIFEST_CONFIG)
    write_json(MANIFEST_FILE, {
        "manifest_version": MANIFEST_VERSION,
        "versions": m["versions"],
        "min_app_version": m.get("min_app_version", {}),
        "notice": m.get("notice"),
    })


def main(held: set[str] | frozenset[str] = frozenset()) -> int:
    config = read_json(CONFIG_FILE)["halls"]
    sources = read_json(SOURCES_FILE) if SOURCES_FILE.exists() else []
    previous = _previous_versions()
    previous_held = _previous_held()
    now = now_local().isoformat()
    halls = []
    for p in sorted(HALLS_DIR.glob("*.json")):
        d = read_json(p)
        version = file_version(p)
        old_version, old_changed = previous.get(d["hall_id"], (None, None))
        hid = d["hall_id"]
        meta = config.get(hid)
        if meta is None:
            print(f"warning: {hid} is not in config/halls.json – add name and coordinates", file=sys.stderr)
        halls.append({
            "id": hid,
            "name": (meta or {}).get("name", d.get("source_name", hid)),
            "short_name": (meta or {}).get("short_name", d.get("source_name", hid)),
            "rink": (meta or {}).get("rink", d.get("source_rink")),
            "municipality": (meta or {}).get("municipality") or next(
                (s["municipality"] for s in sources if s["adapter"] == d["adapter"]), "Okänd"),
            "lat": (meta or {}).get("lat"),
            "lon": (meta or {}).get("lon"),
            "info_url": (meta or {}).get("info_url"),
            "outdoor": bool((meta or {}).get("outdoor", False)),
            "adapter": d["adapter"],
            "status": d["status"],
            "curated": meta is not None,
            "schedule": f"halls/{p.name}",
            "version": version,
            "changed_at": old_changed if old_version == version else now,
        })
        if hid in held:
            halls[-1]["held_since"] = previous_held.get(hid, now)
    halls.sort(key=lambda h: (h["municipality"], h["name"], h["rink"] or ""))
    write_json(INDEX_FILE, {
        "spec_version": SPEC_VERSION,
        "generated_at": now,
        "sources": sources,
        "halls": halls,
        "moved": moved_ids(config, {h["id"] for h in halls}),
    })
    write_manifest()
    print(f"index: {len(halls)} halls")
    return 0


if __name__ == "__main__":
    sys.exit(main())
