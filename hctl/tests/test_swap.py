"""The swap transaction: preflight-before-touch, current-on-port rule,
and the failed-target port release: a gate-failed target that is still
alive and answering its socket is stopped before rollback, so the
fallback can always bind the port."""
import json


def state_of(hctl, name):
    r = hctl("status", name)
    if r.returncode != 0:
        return None
    return json.loads(r.stdout.removeprefix("status: "))["state"]


def test_swap_happy_path(hctl, make):
    port = make("a")
    make("b", port=port)
    assert hctl("start", "a").returncode == 0
    r = hctl("swap", "b")
    assert r.returncode == 0 and f"now serving 'b' on port {port}" in r.stdout
    assert state_of(hctl, "b") == "ready"
    assert state_of(hctl, "a") is None


def test_swap_same_profile_restarts_in_place(hctl, make):
    make("a")
    assert hctl("start", "a").returncode == 0
    r = hctl("swap", "a")
    assert r.returncode == 0 and "to restart it" in r.stdout
    assert state_of(hctl, "a") == "ready"


def test_swap_refuses_without_current_runner(hctl, make):
    """Cold start stays a human action: swap needs a runner on the port,
    or an explicit fallback (the MCP surface inherits this refusal)."""
    make("b")
    r = hctl("swap", "b")
    assert r.returncode == 1 and "no active runner on port" in r.stdout


def test_swap_explicit_fallback_allows_cold_start(hctl, make):
    port = make("a")
    make("b", port=port)
    r = hctl("swap", "b", "a")  # nothing running: fallback is declared, go
    assert r.returncode == 0 and "now serving 'b'" in r.stdout


def test_swap_preflight_gates_before_touching_current(hctl, make):
    """An unverifiable target must never take the working runner down."""
    port = make("a")
    make("broken", port=port, runner=False)
    assert hctl("start", "a").returncode == 0
    r = hctl("swap", "broken")
    assert r.returncode == 1 and "preflight" in r.stdout
    assert state_of(hctl, "a") == "ready"
    hctl("stop", "a")


def test_swap_rollback_when_target_crashes(hctl, make):
    """Target's container dies at once -> fallback (the runner that was
    live) comes back and the verb still reports failure with the cause."""
    port = make("a")
    make("bad", port=port, crash=True)
    assert hctl("start", "a").returncode == 0
    r = hctl("swap", "bad")
    assert r.returncode == 1
    assert "target 'bad' failed" in r.stdout and "restored and ready" in r.stdout
    assert state_of(hctl, "a") == "ready"


def test_swap_gate_failed_alive_target_releases_port(hctl, make):
    """Swap release pin: a gate-failed target stayed ALIVE but
    never reached ready (load never came) while its relay squatted the
    port, so the fallback could not bind and swap reported 
    "manual restart needed". The fix: a gate-failed but socket-answering
    target is stopped FIRST (socket gone => port provably free), then the
    fallback restores normally."""
    port = make("a")
    make("sloth", port=port, stuck=True)
    assert hctl("start", "a").returncode == 0
    r = hctl("swap", "sloth", "--timeout", "3")
    assert r.returncode == 1
    assert "sloth' failed" in r.stdout and "fallback 'a' restored and ready" in r.stdout
    j = hctl("journal", "-n", "80").stdout
    assert "stopping gate-failed-but-alive target 'sloth'" in j
    assert state_of(hctl, "a") == "ready"
    assert state_of(hctl, "sloth") is None


def test_swap_uses_profile_ready_timeout(hctl, make):
    port = make("a")
    make("b", port=port, runner=False)
    make("timed", port=port, run={"ready_timeout": 33})
    assert hctl("start", "a").returncode == 0
    hctl("swap", "timed")  # fails preflight-ish later; journal line is the point
    line = [ln for ln in hctl("journal", "-n", "40").stdout.splitlines()
            if ln.endswith("swap verb target=timed fallback=None timeout=33")]
    assert line, "effective ready_timeout must be journaled"
