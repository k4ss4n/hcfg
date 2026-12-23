"""Runner lifecycle verbs: start / stop / swap around the control socket.

Swappers spawn runners detached and then only talk to the socket; runners
stay orphan-survivable citizens that any later session can adopt the same
way. The runner file itself is hprofile's product - hctl compiles it,
dry-runs it, spawns it, and speaks control socket to it, nothing more.

Swap transaction (agreed design, ADR set): preflight the target while the
current runner still serves; stop current via socket; wait for the relay
port to free; spawn the target; gate on ready through status; on any
failure spawn the fallback (default: the runner that was live). Cold starts
are deliberately not swap's job: swap requires an active runner on the
target's port, unless an explicit fallback is given.

Swap guard: a target that
fails its ready gate may still be ALIVE and holding the port (a load that
never reaches /health). The old code then declared "manual restart needed"
while the port squat was the only thing blocking the fallback. Now a
gate-failed but live target is stopped through its own socket FIRST - the
socket going away is proof its relay released the port - and the fallback
restores normally.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time

from . import journal, profile_view, sockets, viewer as viewer_mod
from .journal import tail as _tail

DEFAULT_TIMEOUT = 120

# workspace.md: a profile name is [A-Za-z0-9._-]+ - no path separators, ever.
# Names arrive from argv and from MCP tool arguments and feed socket/runner/
# log PATHS, so every verb entry validates before any path is built; a raw
# name once let `hctl start ../../x/y` compile-and-exec a file outside the
# workspace (independent review finding, pinned by tests/test_lifecycle.py).
_NAME_RE = re.compile(r"[A-Za-z0-9._-]+\Z")


def valid_name(name) -> bool:
    return name is not None and _NAME_RE.match(str(name)) is not None


def clean_timeout(value):
    """Coerce a --timeout coming from JSON (MCP) the way argparse coerces it
    for the CLI. An un-coercible value must fail BEFORE any spawn, not
    mid-gate with a runner already detached."""
    if value is None:
        return None, ""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return None, "timeout must be an integer number of seconds"
    if value <= 0:
        return None, "timeout must be positive"
    return value, ""


def runner_path(ws, name):
    return ws.runners_dir / f"{name}_runner.py"


def log_path(ws, name):
    return ws.runners_dir / f"{name}.log"


def _setting(ws, name, key):
    return profile_view.run_setting(ws, name, key)


# --- preflight / spawn -------------------------------------------------------

def preflight(ws, name):
    """Compile the runner file and run its --dry-run. Never touches state."""
    path = runner_path(ws, name)
    if not path.is_file():
        return False, (f"runner file runners/{name}_runner.py not found - "
                       "run `hprofile write` for that profile first")
    try:
        compile(path.read_text(), str(path), "exec")
    except SyntaxError as exc:
        return False, f"runner does not compile: line {exc.lineno}: {exc.msg}"
    try:
        proc = subprocess.run([sys.executable, str(path), "--dry-run"],
                              capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"runner --dry-run could not run: {exc}"
    if proc.returncode != 0:
        detail = (proc.stderr.strip() or proc.stdout.strip())[:160]
        return False, f"runner --dry-run failed: {detail}"
    return True, ""


def spawn(ws, name, cfg) -> str:
    """Start the runner detached, logging to runners/<profile>.log.

    Single lifecycle path for every environment: the runner binds its control
    socket, which is both its live proof and the only handle needed to manage
    it (status/stop). Then, if a desktop is reachable, open a tail window so
    the operator sees the boot - decoration, never a dependency.
    """
    cmd = [sys.executable, str(runner_path(ws, name))]
    log = log_path(ws, name)
    ws.runners_dir.mkdir(parents=True, exist_ok=True)
    with open(log, "ab") as fh:
        subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT,
                         start_new_session=True, cwd=str(ws.runners_dir))
    journal.write(ws, f"spawn '{name}' detached log=runners/{name}.log cmd={' '.join(cmd)}")
    where = f"runners/{name}.log"
    if not _setting(ws, name, "viewer"):
        journal.write(ws, f"viewer skipped for '{name}' (run viewer=false)")
        return where
    win = viewer_mod.open_viewer(ws, name, log,
                                 close_on_exit=bool(_setting(ws, name, "viewer_close")),
                                 cfg=cfg)
    return where if win is None else f"{where}, {win}"


def _fatal_block(lines):
    """The last `halogen:` block in a log tail: the fatal line plus the
    hint lines indented under it. The prefix is the entrypoint's
    convention for everything it puts on stderr, and fatals print-then-
    exit - so the LAST block is the fatal one, wherever startup noise
    happened in between."""
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].startswith("halogen:"):
            end = i + 1
            while end < len(lines) and lines[end][:1] in (" ", "\t"):
                end += 1
            return lines[i:end]
    return []


def _death_message(ws, name, where, why):
    """Failure transparency, minimally: surface the engine's own fatal
    line (and its hints) verbatim, not the whole startup log. Deaths
    without an engine block (podman refusals, mount errors) fall back
    to the log's last lines; the pointer to the full log stays either
    way. hcfg frames, never paraphrases."""
    lines = _tail(log_path(ws, name), 400)
    block = _fatal_block(lines) or [l for l in lines if l.strip()][-3:]
    if not block:
        return f"{why} - see {where}"
    return "\n".join(
        [f"{why}: {block[0]}"]
        + [f"      {line}" for line in block[1:]]
        + [f"      full log: {where}"])


def wait_ready(ws, name, timeout: int | None = DEFAULT_TIMEOUT, where=None):
    """Poll the control socket: ready -> ok; dead/failed state -> fail.

    A short grace window lets a freshly spawned runner create its socket
    before a missing socket counts as death. timeout=None waits forever:
    the cold-start gate (nothing to fall back on), where only the runner's
    own death may end the wait - see the run setting cold_start_no_timeout.
    """
    where = where or f"runners/{name}.log"
    start = time.monotonic()
    deadline = None if timeout is None else start + timeout
    seen_socket = False
    while deadline is None or time.monotonic() < deadline:
        snap = sockets.status(ws, name)
        if snap is None:
            if not seen_socket and time.monotonic() < start + 10:
                time.sleep(0.5)
                continue
            return False, _death_message(ws, name, where,
                                         f"'{name}' died during startup")
        seen_socket = True
        state = snap.get("state")
        if state == "ready":
            return True, "ready"
        if state in ("failed", "stopped"):
            return False, _death_message(
                ws, name, where,
                f"'{name}' ended in state {state} (exit {snap.get('exit_code')})")
        time.sleep(1)
    return False, (f"'{name}' not ready within {timeout}s (state "
                   f"{(sockets.status(ws, name) or {}).get('state')}) - see {where}")


def _stop_silent(ws, name):
    """Ask a live runner to stop; wait until its socket is gone. Socket
    absence is the proof: runners unlink it only after their container and
    relay are fully down."""
    if sockets.status(ws, name) is None:
        return True, "already gone"
    try:
        resp = sockets.request(sockets.sock_path(ws, name), {"cmd": "stop"}, timeout=90)
    except (OSError, ValueError) as exc:
        return False, f"stop request failed: {exc}"
    if resp.get("error"):
        return False, resp["error"]
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and sockets.status(ws, name) is not None:
        time.sleep(0.3)
    return True, f"{resp.get('state')} (exit {resp.get('exit_code')})"


# --- verbs (print one-line results, return 0 ok / 1 error) -------------------

def status_verb(ws, name=None, **_):
    if name and not valid_name(name):
        return _fail("status", _bad_name(name))
    if name:
        snap = sockets.status(ws, name)
        if snap is None:
            print(f"status: '{name}' has no live runner")
            return 1
        print(f"status: {json.dumps(snap)}")
        return 0
    snaps = sockets.live_runners(ws)
    if not snaps:
        print("status: no live runners")
        return 0
    for snap in snaps:
        print(f"status: {json.dumps(snap)}")
    return 0


def start_verb(ws, name, timeout=None, _cfg=None, **_):
    if not valid_name(name):
        return _fail("start", _bad_name(name))
    timeout, err = clean_timeout(timeout)
    if err:
        return _fail("start", err)
    cfg = _cfg or {}
    gate_note = timeout
    if timeout is None:
        # A true cold start (nothing serves the target port) has no fallback
        # to roll back to, so its ready gate would only kill a load that was
        # about to succeed (image pull + model load happen inside it). The
        # finite gate stays whenever anything serves the port, whenever the
        # profile opts out, and whenever --timeout was given explicitly.
        port, _ = profile_view.target_port(ws, name)
        if (port is not None
                and _setting(ws, name, "cold_start_no_timeout")
                and sockets.current_on_port(ws, port) is None):
            timeout = None
            gate_note = "none (cold start, nothing to fall back on)"
        else:
            timeout = _setting(ws, name, "ready_timeout")
            gate_note = timeout
    journal.write(ws, f"start verb '{name}' timeout={gate_note}")
    ok, msg = preflight(ws, name)
    if not ok:
        return _fail("start", msg)
    if sockets.status(ws, name) is not None:
        return _fail("start", f"'{name}' already has a live runner")
    where = spawn(ws, name, cfg)
    ok, msg = wait_ready(ws, name, timeout, where)
    if not ok:
        return _fail("start", msg)
    print(f"start: '{name}' ready ({where})")
    return 0


def stop_verb(ws, name, **_):
    if not valid_name(name):
        return _fail("stop", _bad_name(name))
    journal.write(ws, f"stop verb '{name}'")
    if sockets.status(ws, name) is None:
        return _fail("stop", f"'{name}' has no live runner")
    try:
        resp = sockets.request(sockets.sock_path(ws, name), {"cmd": "stop"}, timeout=90)
    except (OSError, ValueError) as exc:
        return _fail("stop", f"stop request failed: {exc}")
    if resp.get("error"):
        return _fail("stop", resp["error"])
    # socket gone = teardown finished and unlinked
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and sockets.status(ws, name) is not None:
        time.sleep(0.3)
    if sockets.status(ws, name) is not None:
        # contract: the runner unlinks only after the relay released the
        # port - if it is still answering, the next start will (correctly)
        # refuse a double start, so say so instead of pretending success
        print(f"stop: '{name}' replied but its socket is still answering - "
              "runner may still hold resources")
        return 1
    print(f"stop: '{name}' {resp.get('state')} (exit {resp.get('exit_code')})")
    return 0


def swap_verb(ws, target, fallback=None, timeout=None, _cfg=None, **_):
    if not valid_name(target) or (fallback is not None and not valid_name(fallback)):
        bad = target if not valid_name(target) else fallback
        return _fail("swap", _bad_name(bad))
    timeout, err = clean_timeout(timeout)
    if err:
        # Same discipline as start: a bad timeout must fail BEFORE anything
        # spawns. A swap that dies mid-gate on a timeout typo takes down a
        # serving runner with its fallback never tried.
        return _fail("swap", err)
    cfg = _cfg or {}
    journal.write(ws, f"swap verb target={target} fallback={fallback} "
                      f"timeout={timeout if timeout is not None else _setting(ws, target, 'ready_timeout')}")

    port, msg = profile_view.target_port(ws, target)
    if port is None:
        return _fail("swap", msg)
    ok, msg = preflight(ws, target)
    if not ok:
        return _fail("swap", f"preflight '{target}': {msg}")
    if timeout is None:
        timeout = _setting(ws, target, "ready_timeout")

    current = sockets.current_on_port(ws, port)
    current_name = current.get("profile") if current else None
    journal.write(ws, f"swap current-on-port={current_name}")
    if current_name is not None and not valid_name(current_name):
        # A live runner that reports an impossible profile name is broken or
        # hostile: nothing swap does with that name - socket path rebuild,
        # fallback defaulting, preflight's compile-and-exec - may proceed.
        return _fail("swap", _bad_name(current_name))
    if fallback is None:
        if current_name is None:
            return _fail("swap",
                         f"no active runner on port {port}; swap needs one "
                         "(cold start is a human action) - or pass an "
                         "explicit fallback profile")
        fallback = current_name
    ok, msg = preflight(ws, fallback)
    if not ok:
        return _fail("swap", f"preflight fallback '{fallback}': {msg}")

    if current_name:
        if current_name == target:
            _print(f"swap: stopping '{target}' to restart it")
        else:
            _print(f"swap: stopping current runner '{current_name}'")
        ok, msg = _stop_silent(ws, current_name)
        if not ok:
            return _fail("swap", f"could not stop current runner: {msg}")
        if not sockets.wait_port_free(port):
            return _fail("swap", f"port {port} still busy after stopping "
                                 f"'{current_name}' - target not started")
    where = spawn(ws, target, cfg)
    ok, msg = wait_ready(ws, target, timeout, where)
    if ok:
        journal.write(ws, f"swap result ok: '{target}' on port {port}")
        print(f"swap: now serving '{target}' on port {port} (ready, {where})")
        return 0

    # rollback: bring back the runner that was known to work
    journal.write(ws, f"swap target failed ({msg}) -> fallback '{fallback}'")
    _print(f"swap: target failed ({msg}) - starting fallback '{fallback}'")
    # Swap guard: the failed target may still be alive and squatting the
    # port (slow load, health never came). Stopping it through its own
    # socket makes the port provably free for the fallback - the old
    # behavior left the operator with "manual restart needed" instead.
    if sockets.status(ws, target) is not None:
        journal.write(ws, f"swap stopping gate-failed-but-alive target '{target}' before fallback")
        _stop_silent(ws, target)
    if not sockets.wait_port_free(port, timeout=15):
        return _fail("swap", f"target '{target}' failed ({msg}); port {port} "
                             "still busy, fallback NOT started - manual restart needed")
    where_f = spawn(ws, fallback, cfg)
    ok2, msg2 = wait_ready(ws, fallback, timeout, where_f)
    if ok2:
        journal.write(ws, f"swap rollback result: fallback '{fallback}' restored")
        return _fail("swap", f"target '{target}' failed ({msg}); "
                             f"fallback '{fallback}' restored and ready")
    journal.write(ws, f"swap BOTH failed: target({msg}) fallback({msg2})")
    return _fail("swap", f"target '{target}' failed ({msg}) AND fallback "
                         f"'{fallback}' failed ({msg2}) - manual restart needed")


def journal_verb(ws, name=None, n=20, **_):
    if name and not valid_name(name):
        return _fail("journal", _bad_name(name))
    path = log_path(ws, name) if name else ws.runners_dir / "lifecycle.log"
    lines = _tail(path, n)
    if not lines:
        return _fail("journal", f"nothing logged at {path} yet")
    for line in lines:
        print(line)
    return 0


def _print(msg):
    print(msg)


def _fail(verb, msg):
    print(f"{verb}: {msg}")
    return 1


def _bad_name(name):
    return (f"invalid profile name {name!r} - names match "
            "[A-Za-z0-9._-]+ and never contain path separators")
