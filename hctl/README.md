# hctl — runner lifecycle and MCP server

Runner lifecycle and hot-swap, for humans (`hctl`) and for LLM agents
(`hctl-mcp`). It consumes what `hprofile` exports — profiles and
generated runners — and never edits either.

## Doctrine

The **control socket is the whole truth** about live runners
([`../schemas/control-socket.md`](../schemas/control-socket.md)):
`runners/<profile>.sock`, newline JSON, `status`/`stop` commands. No
pidfiles, no signals, no process-name archaeology. A runner answers
until its teardown is finished and unlinks the socket only after the
relay port is released — so "socket gone" is proof the port is free.

## `hctl` CLI

    bin/hctl status [PROFILE]         live snapshot(s) as JSON; no args = all
    bin/hctl start PROFILE [--timeout S]
    bin/hctl stop PROFILE             graceful, via the control socket
    bin/hctl swap TARGET [FALLBACK] [--timeout S]
    bin/hctl journal [PROFILE] [-n N] tail the lifecycle journal

Cold start (nothing on the port) waits **unbounded** by default — image
pulls and model loads happen inside that gate; `--timeout` or the
profile's `ready_timeout` opts down. Swap is a transaction: preflight
target → stop current → wait for the port → spawn → gate on ready →
on failure stop the gate-failed target (it may still be alive and
holding the port) and restore the fallback. When a start or swap
fails, the message names the engine's own fatal line and its hints —
the last `halogen:` block of the runner log, verbatim (last log lines
when a non-engine death left no such block) — with a `full log:`
pointer; `hctl journal` remains the full view.

## `hctl-mcp` MCP server

Newline-delimited JSON-RPC 2.0 over stdio. Register in your MCP host as:

    command: "python3", args: ["/abs/path/to/hcfg/hctl/bin/hctl-mcp"]

Twenty-two tools: lifecycle `runner_status`, `runner_start`,
`runner_stop`, `runner_swap`, `journal_tail` (native — the same
functions the CLI calls), plus profile tools `list_profiles`,
`show_profile`, `show_command`, `create_profile`, `copy_profile`,
`rename_profile`, `delete_profile`, `protect_profile`, `add_flag`,
`set_flag`, `rm_flag`, `add_option`, `set_option`, `rm_option`,
`set_run`, `rm_run`, `write_runner`, which **bridge to `hprofile`'s CLI
as a subprocess** (env `HPROFILE_BIN` to point elsewhere). Only
schema-declared arguments are forwarded; a client cannot smuggle extra
argv into the bridged subprocess. A cold `runner_start` (nothing already
serving the target port) intentionally has an unbounded ready gate —
there is no fallback to roll back to — so an MCP caller that must bound
the call passes an explicit `timeout`. The server holds no policy and no
state: permission and confirmation belong to the agent harness. Every
`tools/call` is journaled with pid/ppid unless `journal_mcp` is false.

## Journal

Append-only `runners/lifecycle.log`: one timestamped line per verb,
spawn, gate decision and result, with pid/ppid — the after-the-fact
"who did what when" for both front-ends.

## Config (optional, gitignored)

`<workspace>/config/hctl.json` (schema: `schemas/config.schema.json`):
`probe_desktop` (auto-detect Wayland/X before spawning viewer windows),
`terminal_pref` (log-window launchers, first installed wins),
`journal_mcp`. Malformed values warn and fall back to defaults.

## Run settings

`viewer`, `viewer_close`, `ready_timeout`, `cold_start_no_timeout` are
defined once in
[`../schemas/run-settings.schema.json`](../schemas/run-settings.schema.json)
(override with `HCFG_RUN_SETTINGS_SCHEMA`); the embedded fallback table
in the shared `hcfg` library is pinned to the file by a test. hctl
decides behavior; hprofile edits values.

## Dependencies

Python 3.10+ stdlib; `podman` at runtime (invoked by the runners it
manages); a terminal emulator only if viewers are enabled. Tests:
`pytest` plus a fake `podman` and a contract stub runner
(`tests/stubs/`) — no GPU, no network, no root.

## Tests

    pytest hctl        # ~35 s: lifecycle, swap+rollback, contract, MCP
