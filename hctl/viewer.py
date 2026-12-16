"""Viewer windows: a tail of the runner log in a terminal, best-effort.

The window is a VIEWER, not a parent: closing it tears down nothing, so
runner lifecycle never depends on terminal specifics and exotic setups
(ssh, cron, containers) work identically. Control lives on the control
socket alone (status/stop); the launcher list is cosmetic preference.

Desktop discovery matters because agent shells routinely inherit no
WAYLAND_DISPLAY/DISPLAY even while the operator sits at a desktop; without
it the visible-window behavior silently degrades to log-only. Only
own-user sockets that actually answer a connect are trusted.
"""
from __future__ import annotations

import glob
import os
import shlex
import shutil
import socket
import subprocess

from . import journal

# plain foot auto-starts its server when needed; footclient is NOT used
# because it fails silently when no server runs.
LAUNCHERS = {
    "foot": lambda t, c: ["foot", f"--title={t}", "--", *c],
    "kitty": lambda t, c: ["kitty", f"--title={t}", "--", *c],
    "ghostty": lambda t, c: ["ghostty", f"--title={t}", "-e", *c],
    "alacritty": lambda t, c: ["alacritty", "--title", t, "-e", *c],
    "xterm": lambda t, c: ["xterm", "-title", t, "-e", *c],
}


def _socket_live(path) -> bool:
    """True if something is accepting on this unix socket (stale sockets from
    dead sessions linger on disk and would make the launcher die instantly)."""
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        probe.settimeout(1)
        probe.connect(path)
        return True
    except OSError:
        return False
    finally:
        probe.close()


def desktop_env(probe: bool) -> dict:
    """Env for terminal launching: the caller's display vars when set, else
    a discovered live local session (when probe is on)."""
    env = dict(os.environ)
    if env.get("WAYLAND_DISPLAY") or env.get("DISPLAY"):
        return env
    if not probe:
        return env
    runtime = env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    for sock in sorted(glob.glob(os.path.join(runtime, "wayland-*"))):
        try:
            alive = os.stat(sock).st_uid == os.getuid() and _socket_live(sock)
        except OSError:
            alive = False
        if alive:
            env["WAYLAND_DISPLAY"] = os.path.basename(sock)
            env["XDG_RUNTIME_DIR"] = runtime
            return env
    for xsock in sorted(glob.glob("/tmp/.X11-unix/X*")):
        if _socket_live(xsock):
            env["DISPLAY"] = ":" + os.path.basename(xsock)[1:]
            return env
    return env


def open_viewer(ws, name: str, log, close_on_exit: bool, cfg) -> str | None:
    """Open a terminal window tailing the runner log. Returns a human
    phrase, or None for 'no window' (silent, harmless - log-only then).

    With close_on_exit the window's shell also watches the control socket -
    which every runner unlinks on exit - and quits when it disappears, so
    the terminal closes itself on runner termination. A SIGKILLed runner
    leaves the stale socket file behind on purpose: that window stays open
    to show the anomaly.
    """
    env = desktop_env(bool(cfg.get("probe_desktop", True)))
    if not (env.get("WAYLAND_DISPLAY") or env.get("DISPLAY")):
        return None
    cmd = ["tail", "-n", "+1", "-F", str(log)]
    if close_on_exit:
        sock = shlex.quote(str(ws.runners_dir / f"{name}.sock"))
        # Grace loop first: the runner needs a moment (interpreter start) to
        # bind; without it the very first [ -S ] can fail and the window
        # would blink shut at startup.
        cmd = ["sh", "-c",
               "trap 'kill $tp 2>/dev/null' EXIT; "
               f"tail -n +1 -F {shlex.quote(str(log))} & tp=$!; "
               f"for i in $(seq 1 60); do [ -S {sock} ] && break; sleep 0.5; done; "
               f"while [ -S {sock} ]; do sleep 1; done"]
    for binary in cfg.get("terminal_pref", []):
        build = LAUNCHERS.get(binary)
        if build is None or not shutil.which(binary):
            continue
        try:
            # stdio to DEVNULL: the viewer lives longer than this call;
            # inheriting the caller's stdout would keep any pipe the
            # caller sits behind open and make callers appear to hang.
            subprocess.Popen(build(f"halogen:{name}", cmd),
                             start_new_session=True, env=env,
                             stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        except OSError:
            return None
        journal.write(ws, f"viewer window via {binary} tailing runners/{name}.log")
        return f"viewer window ({binary})"
    return None
