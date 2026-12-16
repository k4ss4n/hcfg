# Contracts between the three tools

The tools never import each other's code. They build on each other
through **file contracts** and a **CLI contract** only; shared plumbing
(workspace resolution, the run-settings table) exists exactly once, in
the `hcfg/` library:

```
hflags ──writes──▶ flags.json ──reads──┐
                                       ├─▶ hprofile
hprofile ──writes──▶ profiles/*.json ──reads──┐      │
hprofile ──writes──▶ runners/<p>_runner.py ──execs──▶ hctl / hctl-mcp
                                   ▲                │
                    control sockets ┴── status/stop ┘
```

| Contract | Producer | Consumer | File |
|---|---|---|---|
| workspace layout | all | all | [workspace.md](workspace.md) |
| flag catalog | hflags `update` | hprofile flag picker | [flags-catalog.schema.json](flags-catalog.schema.json) |
| profile format | hprofile | hctl (port + run settings) | [profile.schema.json](profile.schema.json) |
| run settings (the `run` section) | hctl owns semantics | hprofile edits it | [run-settings.schema.json](run-settings.schema.json) |
| control socket protocol | generated runner (exported by hprofile) | hctl / hctl-mcp | [control-socket.md](control-socket.md) |
| headless CLI contract | hprofile | hctl-mcp tool bridge | below |

## Local state is never committed

Every value the tools need from the local machine (image, models dir,
XRT path, curated options, profiles) lives under the gitignored
`hworkspace/` — including `hworkspace/config/*.json`. Only the JSON
Schemas in this directory and each tool's
`schemas/config.schema.json` + `config.example.json` are committed.

## hprofile CLI contract (consumed by the MCP bridge)

`hprofile`'s headless verbs are a stable machine interface, designed for
scripts and agents:

- one result line on stdout on success; `"<verb>: <problem>"` on error;
- exit code `0` success, `1` operational error, `2` usage error;
- `show` prints the profile as JSON (multi-line) plus a run-settings line;
- reading a profile never mutates it; every mutation is load -> op -> save
  against the on-disk file (no hidden state between invocations).

The hctl-mcp server forwards profile tools to this contract as a
subprocess (never to hprofile's internals), so agents and humans always
drive identical code paths.

## Versioning

Every JSON contract carries an integer `schema` field. A tool reading a
catalog or profile with a higher `schema` than it understands refuses
with an actionable message instead of guessing.
