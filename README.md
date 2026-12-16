# hcfg

A small toolchain for running [halogen](https://github.com/peonist-ai/halogen-flash-server)
flash-server images with podman: a flag catalog, a profile/runner
manager, and a lifecycle + MCP front end. Three tools in one repo:

| tool | binaries | job |
|---|---|---|
| [`hflags/`](hflags/README.md) | `hflags` | fetch/browse the upstream halogen flag catalog |
| [`hprofile/`](hprofile/README.md) | `hprofile` | edit profiles, export hardened standalone runners |
| [`hctl/`](hctl/README.md) | `hctl`, `hctl-mcp` | start/stop/hot-swap runners; MCP server for agents |

The tools build on each other **only through file and CLI contracts** —
never through each other's code. The contracts, workspace layout and
versioning rules are in [`schemas/`](schemas/README.md); shared plumbing
(workspace resolution, run-settings table) lives once in the `hcfg/`
library. The repo is the unit of use: clone it whole, run the binaries
from `bin/` (symlinks) or from each tool folder.

## Quickstart

```bash
./bin/hflags update                # fetch the flag catalog -> hworkspace/flags.json
./bin/hprofile init                # seed local config (edit it before real use)
./bin/hprofile create mymodel      # then edit via TUI or add-flag/set-option verbs
./bin/hprofile write mymodel       # export hworkspace/runners/mymodel_runner.py
./bin/hctl start mymodel           # cold start: waits for health, unbounded by default
./bin/hctl swap othermodel         # hot-swap with automatic rollback
```

All mutable state lives under `hworkspace/` (gitignored). Every tool
also accepts `--workspace DIR`, and `$HCFG_WORKSPACE` overrides the
default for all of them.

## Layout

```
hcfg/      shared library: workspace resolution + run-settings table
hflags/    flag catalog tool (also a python package)
hprofile/  profile editor + runner exporter
hctl/      runner lifecycle CLI + MCP server
bin/       symlinks: hflags, hprofile, hctl, hctl-mcp
schemas/   JSON Schemas + contract docs (single source of truth)
tests/     cross-tool pipeline test + shared-library tests
```

## Requirements

Python 3.10+, stdlib only at runtime. `fzf` (hflags pick UI) and
`whiptail` (hprofile TUI) are optional with documented fallbacks;
`podman` is needed at run time by the runners themselves; `pytest >= 7`
is dev-only and never imported by shipped code.

## Environment

| variable | effect |
|---|---|
| `HCFG_WORKSPACE` | workspace root for all tools (beats the default) |
| `HCFG_RUN_SETTINGS_SCHEMA` | replace the run-settings schema file |
| `HFLAGS_CONFIG`, `HPROFILE_CONFIG`, `HCTL_CONFIG` | per-tool config file path |
| `HFLAGS_CATALOG`, `HPROFILE_PROFILES_DIR`, `HPROFILE_RUNNERS_DIR`, `HCTL_RUNNERS_DIR` | per-path overrides |
| `HFLAGS_BIN`, `HPROFILE_BIN` | how hprofile/hctl find each other's binaries |

## Tests

```bash
pytest hflags hprofile hctl tests
```

No GPU, no network, no root: a fake podman and a contract-stub runner
drive the full lifecycle, and `tests/test_pipeline.py` runs the whole
three-tool chain through public surfaces only. Each tool's own suite
(`pytest hflags`, ...) runs on its own too.

## Vendoring

This repo is the supported unit. If you must vendor a single tool
somewhere else: copy the tool folder plus `hcfg/` and `schemas/` side by
side and set `HCFG_WORKSPACE` explicitly — the default `hworkspace/`
lives next to the `hcfg/` directory.

## Design decisions

- **Contracts over imports.** Tools communicate through file contracts and
  one CLI contract (`schemas/`), never each other's internals; shared
  code exists exactly once, in the `hcfg/` library.
- **One shared workspace**, resolved identically by all tools
  (`--workspace` > `$HCFG_WORKSPACE` > `<repo>/hworkspace`). Sharing is
  explicit — point the tools at one directory and they form a pipeline.
- **Nothing machine-local is committed.** Image name, model paths and
  curated lists live in gitignored `hworkspace/config/*.json`; every
  field has a documented default, so *no config file is a valid setup*
  and only schemas + examples are tracked.
- **Run settings have one source of truth.** The `x-settings` table in
  `schemas/run-settings.schema.json` carries keys, types and defaults;
  profiles store only explicit deviations, so changing a default never
  rewrites profiles. An embedded fallback is pinned to the file by a
  test; `HCFG_RUN_SETTINGS_SCHEMA` overrides it for experiments.
- **The control socket is the only proof of life.** No pidfiles, no
  signals. A runner unlinks its socket only after its relay port is
  released, so "socket gone" proves the port is free — swap sequencing
  relies on exactly that.
- **Cold starts wait; swaps roll back completely.** A cold start has no
  fallback to restore, so its ready gate waits unbounded by default.
  Swap is a transaction; a gate-failed but still-alive target is stopped
  through its own socket before the fallback returns.
- **The MCP server is a dumb pipe with a memory.** Zero policy, zero
  state (that belongs to the agent harness); native lifecycle tools call
  the same functions as the CLI, profile tools bridge to `hprofile`'s
  CLI contract as a subprocess; every call is journaled (opt-out).
- **Generated runners are hardened deliverables:** baked config,
  `--network=none`, read-only model mounts, `no-new-privileges`, and a
  loopback relay instead of any host port binding.
- **Tests are part of the contract:** same-basename suites coexist via
  pytest importlib mode; everything runs fake-podman, offline, without
  depending on the machine it was written on.

## License

0BSD (zero-clause BSD) — see [LICENSE](LICENSE).
