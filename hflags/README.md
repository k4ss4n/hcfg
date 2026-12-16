# hflags — halogen flag catalog

Fetches the upstream halogen `FLAGS.md` into the workspace **flag
catalog** and makes it queryable — headless for scripts, interactive for
humans. `hprofile`'s flag picker consumes this catalog; nothing else
writes it.

## Usage

    bin/hflags update                    fetch FLAGS.md -> <workspace>/flags.json
    bin/hflags update --from FLAGS.md    offline ingest (tests, air-gapped runs)
    bin/hflags list [--section perf] [--json]
    bin/hflags search kv                substring over flag/description/section
    bin/hflags show HALOGEN_CTX         one flag as JSON
    bin/hflags default HALOGEN_CTX      just the documented default cell
    bin/hflags sections                 section -> flag count
    bin/hflags info                     source, fetched_at, count
    bin/hflags pick [--json]            interactive pick (fzf preview UI;
                                        numbered-list fallback without fzf)

`pick --json` is a machine contract: one JSON line on selection, exit
`130` on cancel. This is how `hprofile` delegates its flag picker.

Exit codes: `0` ok, `1` error, `2` usage, `130` picker cancelled.

## Config (optional, gitignored)

`<workspace>/config/hflags.json` (see `config.example.json`, `--help`
for the env override `HFLAGS_CONFIG`): flags URL, fetch timeout, fzf
theme. An absent file means documented defaults — the tool works on any
machine without setup. Schema: `schemas/config.schema.json`.

## Contract

Writes `<workspace>/flags.json` per
[`../schemas/flags-catalog.schema.json`](../schemas/flags-catalog.schema.json).
A zero-flag parse never overwrites a good catalog, and a catalog with a
newer `schema` version is refused with an actionable message.

## Dependencies

Python 3.10+ stdlib; `fzf` optional (interactive pick only). Tests:
`pytest` (dev-only, never imported by the tool).

## Tests

    pytest hflags        # ~1 s, fully sandboxed in a tmp workspace
