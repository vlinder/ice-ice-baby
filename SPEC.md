# Data spec (version 2)

All generated data lives in `public/data/` and is served as static JSON next to the site.

```
public/data/
  manifest.json       entry point: which data versions exist and where (see below)
  index.json          one entry per hall, points to its schedule file
  sources.json        last run status and timestamps per adapter
  halls/<hall_id>.json
```

Clients start at `manifest.json`, not `index.json`; see
[Versions and compatibility](#versions-and-compatibility).

A hall file holds only what the source says, with no run timestamps, so it changes only
when the schedule changes. `fetched_at` and `last_attempt_at` live on the hall's source in
`sources.json` (and `index.json`), matched by `adapter`. A run where nothing changed then
touches just those two files, and `git log` on a hall file lists real schedule changes.
Version 1 also had `fetched_at` and `last_attempt_at` in every hall file.

Formal JSON Schemas: [`schema/manifest.schema.json`](schema/manifest.schema.json),
[`schema/index.schema.json`](schema/index.schema.json) and
[`schema/hall.schema.json`](schema/hall.schema.json). CI rejects any file that does not validate.

## Conventions

- **Dates** are `YYYY-MM-DD`, **times** are `HH:MM`, both in local Swedish wall-clock time
  (Europe/Stockholm). No offsets, so daylight saving time cannot shift a session.
- **Timestamps** (`fetched_at`, `last_attempt_at`, `generated_at`) are ISO 8601 with offset.
- **`hall_id`** is a stable slug produced by the adapter, prefixed with the municipality,
  e.g. `stockholm-ostermalms-idrottsplats-ishallen`, `tyreso-fontanahallen`.
- **`stick`** is one of `shared` (delad is: part with stick, part without), `with_stick`,
  `no_stick`, `unknown`. Swedish labels belong in the UI, not the data.

## Hall file

```json
{
  "spec_version": 2,
  "hall_id": "stockholm-ostermalms-idrottsplats-ishallen",
  "adapter": "stockholm-motionera",
  "source_name": "Östermalms idrottsplats",
  "source_rink": "Ishallen",
  "status": "ok",
  "error": null,
  "source_updated": "2026-10-27T16:03",
  "covers": { "from": "2026-10-26", "to": "2026-11-08" },
  "sessions": [
    {
      "date": "2026-11-06", "start": "12:00", "end": "15:00",
      "stick": "shared",
      "source_url": "https://motionera.stockholm/skridskoakning/",
      "note": null
    }
  ]
}
```

Two sessions on the same date where one ends exactly when the next starts, and that agree
on every other field (`stick`, `note`, `tags`, `changed`, `source_url`), are published as
one session (`pipeline.run` joins them). Booking systems often split one block into
several bookings, and two times would look like a break.

### `covers` — what an empty day means

`covers` is the date range the source actually describes. Inside it, a day with no
sessions means **no public skating**. Outside it, the answer is **unknown** (the source
hasn't published that far yet). The frontend shows these differently: blank vs. "?".

How adapters set it:

- **Booking systems** (Rbok boards, FRI-GO lists and schedules, Interbook lists, Actor
  calendars): today until the last day the list reaches, or the period asked for
  (`HORIZON_DAYS`, six weeks) where the system answers for any period. FRI-GO schedules
  stop before the first day the system blocks from viewing. An Rbok board shows at most 100 rows, so a full board's last day may be cut
  short and is left out. When one source has a list per hall, each hall gets its own range.
- **Dated lists on a web page** ("Vecka 45", "6/11 13.00–16.50"): the days the page lists.
- **Recurring weekly schedules** ("Måndagar 14.00–15.45"): from today for 28 days
  (`RECURRING_HORIZON_DAYS`), cut at the season dates the page states. Holiday blocks and
  "avvikande tider" override the weekly times on their dates.

### `status`

| value   | meaning |
|---------|---------|
| `ok`    | the last attempt succeeded; sessions are current |
| `stale` | the last attempt failed; sessions are kept as-is from the source's `fetched_at` |
| `error` | the last attempt failed and no good data has ever been fetched |

The frontend also treats data as possibly outdated when the source's `fetched_at` is older than 36 hours,
or when the hall's `held_since` (see [Index file](#index-file)) is.

### Optional session fields

- `note`: free text from the source that doesn't map to `stick`.
- `changed: true`: the source marks the time as changed after first publication
  (Stockholm uses bold text for this).
- `tags`: themes the source gives the session. Today the only tag is `disco`
  (skridskodisco, discoåkning, "JULLOV-SKRIDSKODISCO"). Adapters set it with
  `tags_from_text()` on the source's own wording for the session, and any note that mentions
  disco gets the tag automatically, so the wording doesn't have to survive as a note.
  Omitted when empty. The site marks these sessions and can filter on them.

## Index file

`index.json` merges each hall file with hand-curated metadata from
[`config/halls.json`](config/halls.json) (display name, short name, coordinates,
link to the facility). A hall that appears in a source but not in the config is still
published with `"curated": false` and `lat`/`lon` set to `null`, and is flagged for review.

Each hall entry also carries:

- `version`: the first 12 hex digits of the SHA-256 of the hall file's bytes. It changes
  exactly when the file does (sessions, covers, status, problems, …).
- `changed_at`: when the hall file's contents last changed. `build_index` carries it over
  from the previous `index.json` while `version` is the same, and sets it to the build time
  when the version is new (or the hall, or the field, is new).

- `held_since` (optional): the hall's new data has been held back for review since then, and
  the published file is the one from before. Set by `pipeline.hold`, carried over while the hold
  lasts, and gone once the hall is published again. The site shows the hall as possibly outdated
  once it has been held for 36 hours.

`pipeline.validate` checks that every `version` matches its file. The site fetches a hall
file only when its `version` is new, as `halls/<id>.json?v=<version>`: that URL always
means the same contents, so the browser may reuse its cached copy. It checks the bytes
against `version` and fetches past every cache on a mismatch.

`"outdoor": true` in the config marks outdoor ice, whose times depend on the weather. It is
copied to `index.json` (`false` when absent), and the site shows such halls with a badge.

One facility can have several rinks (A-hallen/B-hallen, or parts of the same outdoor ice that
are used for different things). Each rink is its own hall; they share `name` and coordinates
and differ in `rink` and `short_name`. The site shows one map marker per facility.

**Moved ids.** `index.json` has `moved`: hall ids that no longer exist mapped to the hall
that replaced them, e.g. a rink the source renamed or parts merged into one ice. Clients
that store hall ids (favourites in the app) look up an id they cannot find and switch to its
new one; an id that is neither a hall nor in `moved` belongs to a rink that is gone.
`build_index` builds it from the config: a hall's `aliases`, the ids under its `parts`, and
`previous_ids` (for a deliberate rename, list the old id there). Chains are followed to the
end, so every value is a current hall, and no key is ever a current hall: **a hall id is
never reused for another rink.** Entries stay as long as the config lists them.

**Aliases.** A source sometimes names the same rink differently from week to week, which
gives a different hall id for each wording. List the other ids under `"aliases"` on the
hall in the config: `pipeline.run` files their sessions, covered ranges and problems under
that hall, and deletes hall files left under an alias id. An alias may not be a hall of its
own or belong to two halls. A wording that is not listed still shows up as a new hall and is
flagged for review.

## Versions and compatibility

The website is deployed together with its data, but other clients are not: an installed app
can be months old, and a page can stay open across a deploy. The published data is therefore
a contract with every client version still in use.

### `manifest.json`

```json
{
  "manifest_version": 1,
  "versions": {
    "2": {"index": "index.json", "status": "current", "sunset": null}
  },
  "min_app_version": {"ios": null, "android": null},
  "notice": null
}
```

- `versions`: each published **major** version of the data, with its index (relative to
  `manifest.json`; the index's `schedule` paths are relative to the index), `status`
  (`current` for exactly one, the highest; `deprecated` for older ones still published) and
  `sunset` (the last day a deprecated version is published, or `null`).
- `min_app_version`: per platform, the lowest app version still supported; an older app asks
  the user to update. `null` = no minimum.
- `notice`: `{"text", "url"}` that every client shows (an outage, a planned change), or `null`.

Edit [`config/manifest.json`](config/manifest.json); `build_index` publishes it, and
`pipeline.validate` checks that every listed index exists with the right `spec_version`.
`manifest.json` is the one file whose format never breaks: it only ever gains optional
fields. Its own URL never changes.

A client reads the manifest, then the highest version it understands. If none is listed,
its data is no longer published: it shows a message (the website asks for a reload, the app
asks for an update) and keeps any data it already has. If its version is `deprecated`, it can
say that a newer version exists. If the manifest cannot be read, version 2 is at
`index.json`.

### What is a breaking change

Within a major version, the data only changes in ways old clients can live with:

| Not breaking (same major) | Breaking (new major) |
|---|---|
| a new optional field, in any file | removing or renaming a field |
| a new value in a list of values (`stick`, `status`, `tags`, …) | changing a field's type, unit or meaning |
| a new file | making an optional field required for clients |
| a hall appearing, disappearing or moving (see `moved`) | moving or restructuring files (e.g. facilities as their own list) |

So **clients must** ignore fields and files they do not know, show an unknown value in a
list neutrally (an unknown `stick` like `unknown`, an unknown tag not at all), and not
validate strictly against these schemas (`additionalProperties: false` is for checking what
the pipeline writes, not for reading it). The schemas mark as required what the pipeline
always writes; a client should still cope with a field added after its release being absent.

### Introducing a new major version

1. Write the new version next to the old one, e.g. `data/v3/index.json` and `data/v3/halls/`,
   from the same run; the old version keeps its paths.
2. Add it to `config/manifest.json` as `current`, and set the old one to `deprecated` with a
   `sunset` date.
3. Keep publishing the old version at least until its sunset: three to six months after the
   app release that reads the new one, or until app store statistics show almost no installs
   of older versions. Raise `min_app_version` before removing it.
4. Remove the old version from the manifest, then stop writing it.

Additions to version 2 so far, for clients that started earlier: `outdoor` in the index
(2026-11), `version` and `changed_at` per hall (2026-11), `moved` and `manifest.json` (2026-12).

## Adapter contract

An adapter is a Python module in `adapters/` registered in `adapters/__init__.py`:

| name | purpose |
|------|---------|
| `NAME` | unique id, e.g. `stockholm-motionera` |
| `MUNICIPALITY` | display name of the municipality |
| `SOURCE_URL` | the page a human can open to verify |
| `fetch() -> dict[str, str]` | download raw documents (the only part touching the network) |
| `parse(raw, today) -> AdapterResult` | pure function: raw documents → halls and sessions |

Sources that share a system have a shared parser, and each municipality's module only holds
its URLs and hall mapping: `adapters/rbok.py` (Rbok information boards),
`adapters/frigo.py` (FRI-GO booking lists), `adapters/frigo_schema.py` (FRI-GO public
schedules) and `adapters/actor_scheduler.py` (Actor Smartbook booking calendars). Hand-written municipal pages each have their own
parser (`*_web.py`), built from the helpers at the bottom of `adapters/common.py`
(`time_ranges`, `stick_from_text`, `expand_weekly`, `recurring_window`, ...).

Rules for `parse`:

1. **Fail loudly on layout changes.** If the page doesn't look as expected, raise
   `ParseError` rather than returning partial or empty data.
2. **Skip and warn on lines you can't read.** Anything that isn't a time and isn't an explicit
   "no times" goes into `warnings`. Start the warning with the hall id
   (`"huddinge-visattrahallen: …"`) so it is attached to that hall, and quote the source text
   with `!r` so it can be shown. Warnings never hold data back: see *Problems and corrections*.
3. **Report `covers` honestly**: only the range the source really describes.
4. **Never guess times.** No LLM, no fuzzy matching. Unknown is better than wrong.
   A typo like `15-30-17.50` becomes a warning, not a best guess.
5. **Say when a source is empty on purpose.** If the source itself says there are no
   times ("Inga aktuella bokningar", "Tack för den här säsongen"), return the known halls
   with no sessions and set `empty_reason`. Otherwise an adapter with zero sessions is
   flagged for review. If such a page later shows something unexpected, raise `ParseError`.

Every adapter needs a saved HTML fixture in `tests/fixtures/` and tests for its parser.

## Pipeline and checks

1. `python -m pipeline.run` runs every adapter in isolation. A failing source marks its halls
   `stale` and leaves every other source untouched.
2. `python -m pipeline.build_index` writes `index.json`.
3. `python -m pipeline.validate` checks schemas plus semantic rules (end after start,
   hours within 05:00–24:00, sorted, no duplicates, index ↔ files consistent). Failure = nothing is published.
4. `python -m pipeline.anomalies` compares against the published data (git `HEAD`) and flags
   for review when:
   - a hall is new, or missing from `config/halls.json`
   - a hall had sessions in the overlapping future window and now has none
   - more than 50 % of a hall's sessions in the overlapping window changed, and at least 6 sessions
     were added or removed in total
   - an adapter succeeded but produced zero sessions in total, unless it set `empty_reason`

   Week rollovers are not flagged, because only the date range both versions cover is compared.

   Each finding names the halls it concerns (all of an adapter's halls for the zero-sessions rule),
   listed as `held` in `anomalies.json`.
5. `python -m pipeline.hold --stash DIR` holds those halls back: their new files move to `DIR`,
   the published files are put back (a new hall is left out), and `index.json` is rebuilt so held
   halls keep their `version` and `changed_at` and get `held_since`. Everything else is published.
6. `python -m pipeline.hold --restore DIR` (on the `data-review` branch) puts the held halls' new
   files back and rebuilds the index, so the review PR changes only those halls.

## Problems and corrections

When a parser skips something it could not read, the rest of the source is still published.
The skipped parts are recorded on the hall file as `problems`:

```json
"problems": [
  {"hall_id": "huddinge-visattrahallen",
   "message": "huddinge-visattrahallen: Måndag: unreadable time '11-00–12.50'",
   "source_text": "11-00–12.50"}
]
```

`hall_id` is the hall the problem concerns, or `null` when the warning names no hall and so
applies to every hall of the source (it is then stored on each of them). `source_text` is
the text from the source that could not be read, or `null` if the warning quotes none.

The site marks such halls "tider kan saknas", with a plain-language explanation on hover or
tap. `python -m pipeline.problem_report --github` keeps one GitHub issue (label
`parser-problem`) per source with problems. Each issue holds a ready-made prompt for a coding
agent: check the source quickly, paste the prompt, and the agent adds a correction or fixes the
parser and opens a pull request. The issue is updated when the problems change, and closed when
a run reads the source cleanly.

**Corrections** (`config/corrections.json`) are typo fixes a human has confirmed. Before
parsing, each `text` is replaced by its `read_as` in the fetched documents. A correction only
applies while the source still shows that exact text, so it stops by itself when the page is
fixed. Corrections that matched nothing are listed in the source's issue so they can be removed.
`sources.json` records `corrections_used` and `corrections_unused` for each source.

Every run commits to `main` and deploys, apart from the held halls. Held halls → their new data
is pushed to the `data-review` branch as a PR, rebuilt from `main` each run. Merging it publishes
them; a run that holds nothing closes it.
Source failure → stale markers are published and a single `source-failure` issue is opened.
