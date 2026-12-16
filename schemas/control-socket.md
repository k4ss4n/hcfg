# Control socket protocol

Every generated runner binds **one unix socket** as its live proof. This is
the entire interface between a runner and whoever manages it — no pidfiles,
no signal archaeology. Binding the socket is also the double-start guard; a
socket that refuses a connection is a corpse, and the next runner unlinks
and rebinds it.

- Path: `<workspace>/runners/<profile>.sock`
- Transport: `AF_UNIX` stream, newline-delimited JSON, one object per line.
- A client may open several short-lived connections; each connection may
  carry several commands.

## Commands

```json
{"cmd": "status"}
{"cmd": "stop"}
```

### `status` — immediate reply

```json
{"profile": "p", "state": "ready", "container": "name-hex", "port": 8731, "exit_code": null}
```

`port` is the profile's published port as a number when it is numeric
(the normal case); clients that compare it should stringify both sides.

`state` transitions:

```
starting ──(first /health 200 through the runner's own relay)──▶ ready
starting ──(container exits)────────────────────────────────────▶ failed
ready    ──(container exits)────────────────────────────────────▶ stopped
```

`stop` adds `"ok": true` to the same snapshot shape. An unknown command
replies `{"error": "..."}` — a live runner never dies on a bad request.

### `stop` — graceful teardown, replies when done

Runs the full teardown (podman stop → relay close → state finalize), then
replies with the final snapshot (up to 60 s). The runner unlinks its socket
only **after** the relay listener is closed, so "socket gone" proves the
relay port is free for whoever starts next — `hctl swap` depends on this
when it waits between stopping a runner and starting the next one.

## Live-runner semantics for clients

- connect refused / socket missing ⇒ not live (dead or never started).
- `failed`/`stopped` answers briefly before the socket disappears (the
  client learns *why* it went away before the proof is gone).
- A `stop` whose reply never arrives (runner killed mid-teardown) is treated
  as dead by clients once the socket stops answering.

## Dry run

`<profile>_runner.py --dry-run` prints the exact podman command and the
relay plan and exits 0 without touching state. `hctl` uses it as preflight
alongside a `compile()` syntax check.
