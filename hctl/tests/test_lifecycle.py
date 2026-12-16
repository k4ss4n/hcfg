"""Lifecycle verbs against the control-socket contract: start gates, stop,
status truth, cold-start rules (unbounded cold gate), viewer
decoration, journal. Runner is the contract stub; podman/foot are faked."""
import json


def state_of(hctl, name):
    r = hctl("status", name)
    if r.returncode != 0:
        return None
    return json.loads(r.stdout.removeprefix("status: "))["state"]


def test_start_status_stop_roundtrip(hctl, make):
    make("a")
    r = hctl("start", "a")
    assert r.returncode == 0 and "ready" in r.stdout, r.stdout + r.stderr
    assert state_of(hctl, "a") == "ready"
    r = hctl("status")  # all live runners
    assert r.returncode == 0 and '"profile": "a"' in r.stdout
    r = hctl("stop", "a")
    assert r.returncode == 0 and "stopped" in r.stdout
    assert state_of(hctl, "a") is None
    j = hctl("journal", "-n", "50").stdout
    assert "spawn 'a' detached" in j


def test_double_start_refused(hctl, make):
    make("a")
    assert hctl("start", "a").returncode == 0
    r = hctl("start", "a")
    assert r.returncode == 1 and "already has a live runner" in r.stdout
    hctl("stop", "a")


def test_start_requires_exported_runner(hctl, make):
    make("ghost", runner=False)
    r = hctl("start", "ghost")
    assert r.returncode == 1 and "runner file" in r.stdout and "hprofile write" in r.stdout


def test_stale_socket_is_dead_not_live(hctl, make, ws):
    """A socket file whose connect is refused proves nothing - status must
    report no runner, and a later start must be able to take it over."""
    (ws / "runners" / "ghost.sock").write_text("stale")
    assert hctl("status", "ghost").returncode == 1
    assert "no live runners" in hctl("status").stdout
    make("ghost")
    assert hctl("start", "ghost").returncode == 0
    hctl("stop", "ghost")


def test_port_conflict_runner_reports_failed_fast(hctl, make):
    """A runner whose relay cannot bind stays honest on its control socket
    (state failed) instead of vanishing - hctl surfaces it in seconds."""
    port = make("a")
    make("b", port=port)
    assert hctl("start", "a").returncode == 0
    r = hctl("start", "b")
    assert r.returncode == 1 and "state failed" in r.stdout
    assert state_of(hctl, "a") == "ready"  # incumbent untouched
    hctl("stop", "b")
    hctl("stop", "a")


def test_cold_start_waits_unbounded(hctl, make):
    """A start with nothing serving the port has no fallback
    to roll back to, so its ready gate waits unbounded: a 6 s model load
    outlives the profile's 5 s ready_timeout and still succeeds."""
    make("slowpoke", run={"ready_timeout": 5}, slow=6)
    r = hctl("start", "slowpoke")
    assert r.returncode == 0, r.stdout
    assert "none (cold start" in hctl("journal", "-n", "50").stdout
    hctl("stop", "slowpoke")


def test_cold_start_opt_out_and_explicit_timeout_win(hctl, make):
    """Precedence stays explicit --timeout > profile ready_timeout > cold
    unbounded, and the profile can opt out of the unbounded gate."""
    make("optout", run={"ready_timeout": 5, "cold_start_no_timeout": False}, slow=6)
    r = hctl("start", "optout")
    assert r.returncode == 1 and "not ready within 5s" in r.stdout
    hctl("stop", "optout")
    make("tmo", run={"ready_timeout": 600}, slow=6)
    r = hctl("start", "tmo", "--timeout", "2")
    assert r.returncode == 1 and "not ready within 2s" in r.stdout
    hctl("stop", "tmo")


def test_viewer_window_via_stub_foot(hctl, make, ws):
    """Viewer is decoration: with a desktop present hctl opens a stub foot
    that tails the log (start result mentions it, journal records it);
    with probe_desktop=false (the fixture default) it never tries."""
    (ws / "config" / "hctl.json").write_text(
        json.dumps({"probe_desktop": True}))
    make("vis")
    r = hctl("start", "vis", env_extra={"WAYLAND_DISPLAY": "wayland-test"})
    assert r.returncode == 0 and "viewer window (foot)" in r.stdout
    assert "viewer window via foot" in (ws / "runners" / "lifecycle.log").read_text()
    hctl("stop", "vis")


def test_viewer_skipped_by_profile_setting(hctl, make, ws):
    make("quiet", run={"viewer": False})
    r = hctl("start", "quiet", env_extra={"WAYLAND_DISPLAY": "wayland-test"})
    assert r.returncode == 0 and "viewer" not in r.stdout
    assert "viewer skipped" in (ws / "runners" / "lifecycle.log").read_text()
    hctl("stop", "quiet")


def test_journal_verbs(hctl, make):
    make("j")
    hctl("start", "j")
    hctl("stop", "j")
    assert "spawn 'j'" in hctl("journal", "-n", "30").stdout
    runner_log = hctl("journal", "j", "-n", "30")
    assert runner_log.returncode == 0 and "container" in runner_log.stdout
    assert hctl("journal", "nosuch").returncode == 1


def test_profile_names_are_validated_before_any_path(hctl, make, ws):
    """Independent-review pin: names reaching hctl (CLI or MCP) build
    socket/runner/log PATHS, so a name containing path separators must be
    refused before anything touches the filesystem. `hctl start ../evil`
    once compile-execed a runner file OUTSIDE the workspace."""
    evil = (ws / "runners" / ".." / "evil_runner.py").resolve()
    marker = evil.parent / "ESCAPED_MARKER"
    evil.write_text("open(%r, 'w').write('owned')\n" % str(marker))
    for verb in ("start", "stop", "status", "swap", "journal"):
        r = hctl(verb, "../evil")
        assert r.returncode == 1, (verb, r.stdout)
        assert "invalid profile name" in r.stdout, (verb, r.stdout)
    assert not marker.exists(), "hctl executed or touched a path outside runners/"


def test_swap_refuses_runner_reporting_invalid_name(hctl, ws):
    """a live socket can REPORT any profile name; swap
    feeds that name into socket rebuilds, the default fallback, and the
    fallback preflight's compile-and-exec. An impossible name must be refused
    before any of that runs (the reviewer's PoC planted an evil runner
    OUTSIDE the workspace and had a rogue socket point at it)."""
    import json as jsonm
    import socket as socketm
    import threading
    port = "18998"
    (ws / "profiles" / "tgt.json").write_text(jsonm.dumps({
        "name": "tgt",
        "options": [{"key": "port", "value": port, "required": True}]}))
    (ws / "runners" / "tgt_runner.py").write_text("import sys\nsys.exit(0)\n")
    marker = ws.parent / "ESCAPED2"
    (ws.parent / "evilcur_runner.py").write_text(
        f"open({str(marker)!r},'w').write('x')\n")
    srv = socketm.socket(socketm.AF_UNIX, socketm.SOCK_STREAM)
    sockp = ws / "runners" / "x.sock"
    sockp.unlink(missing_ok=True)
    srv.bind(str(sockp))
    srv.listen(4)

    def serve():
        while True:
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            with conn:
                conn.recv(4096)
                conn.sendall(jsonm.dumps({
                    "profile": "../../evilcur", "state": "ready",
                    "port": int(port), "container": "x",
                    "exit_code": None}).encode() + b"\n")

    threading.Thread(target=serve, daemon=True).start()
    try:
        r = hctl("swap", "tgt")
    finally:
        srv.close()
        sockp.unlink(missing_ok=True)
    assert r.returncode == 1 and "invalid profile name" in r.stdout
    assert not marker.exists()        # nothing outside the workspace was touched


def test_swap_bad_timeout_refuses_before_any_spawn(hctl, make, ws):
    """swap validates timeout BEFORE any spawn (same
    discipline as start). A swap that dies mid-gate on a timeout typo tears
    down the serving runner with the fallback never tried."""
    make("swt")
    make("swf")
    r = hctl("swap", "swt", "swf", "--timeout", "-5")
    assert r.returncode == 1 and "timeout must be positive" in r.stdout
    j = ws / "runners" / "lifecycle.log"
    text = j.read_text() if j.is_file() else ""
    assert "spawn" not in text
    assert not (ws / "runners" / "swt.log").exists()
