"""Hold back the halls pipeline.anomalies flagged, so every other hall can be published.

  --stash DIR    For each hall listed under "held" in anomalies.json: move its new file into
                 DIR, put back the published file (git HEAD), or remove the file if the hall
                 was never published. Then rebuild index.json on top of the published one,
                 so held halls keep their version and changed_at and get `held_since`.
  --restore DIR  Copy the stashed files back and rebuild index.json: the data for the
                 review PR, which publishes the held halls when merged.

Usage:  python -m pipeline.hold (--stash DIR | --restore DIR) [--baseline-ref HEAD]
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from . import build_index
from .paths import HALLS_DIR, INDEX_FILE, ROOT, read_json


def published_bytes(ref: str, path: Path) -> bytes | None:
    """The file's bytes at `ref`, unchanged (so its version hash stays the same), or None."""
    rel = path.relative_to(ROOT).as_posix()
    try:
        return subprocess.run(["git", "show", f"{ref}:{rel}"], cwd=ROOT, capture_output=True, check=True).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def stash(held: list[str], stash_dir: Path, ref: str) -> None:
    stash_dir.mkdir(parents=True, exist_ok=True)
    for hid in held:
        path = HALLS_DIR / f"{hid}.json"
        if not path.exists():
            continue
        shutil.move(path, stash_dir / path.name)
        old = published_bytes(ref, path)
        if old is not None:
            path.write_bytes(old)
        print(f"held: {hid} ({'published version kept' if old is not None else 'not published yet'})")
    # Rebuild on top of the published index, so held halls keep their changed_at.
    old_index = published_bytes(ref, INDEX_FILE)
    if old_index is not None:
        INDEX_FILE.write_bytes(old_index)
    build_index.main(held=set(held))


def restore(stash_dir: Path) -> None:
    for p in sorted(stash_dir.glob("*.json")):
        shutil.copyfile(p, HALLS_DIR / p.name)
        print(f"restored for review: {p.stem}")
    build_index.main()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--stash", type=Path)
    mode.add_argument("--restore", type=Path)
    ap.add_argument("--baseline-ref", default="HEAD")
    ap.add_argument("--anomalies", type=Path, default=ROOT / "anomalies.json")
    args = ap.parse_args(argv)
    if args.stash:
        stash(read_json(args.anomalies).get("held", []), args.stash, args.baseline_ref)
    else:
        restore(args.restore)
    return 0


if __name__ == "__main__":
    sys.exit(main())
