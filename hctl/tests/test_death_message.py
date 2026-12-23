"""Death messages carry the engine's own fatal block, not the whole log.

The entrypoint prints every stderr line with a `halogen: ` prefix and
fatals print-then-exit, so the LAST prefixed block is the fatal one and
its indented hint lines carry the fix. Deaths without such a block
(podman refusals) fall back to the log's last lines; the `full log:`
pointer always rides along. Provenance: user decision 2026-12-23 -
the failure message names the error, `hctl journal` stays the full view.
"""


def write_log(ws, name, text):
    (ws / "runners" / f"{name}.log").write_text(text)


def test_engine_fatal_shown_noise_suppressed(hctl, make, ws):
    make("crash", crash=True)
    write_log(ws, "crash",
              "loading model, please wait\n" * 5
              + "halogen: NOTE oom_score_adj could not be raised\n"
              + "still loading\n"
              + "halogen: no checkpoint at /models/ghost.hgn\n"
              + "  mount it:  -v /path/to/models:/models:ro\n"
              + "  or point:  -e HALOGEN_CHECKPOINT=/models/<file>.hgn\n")
    r = hctl("start", "crash")
    out = r.stdout + r.stderr
    assert r.returncode == 1
    assert "ended in state failed" in out
    # the fatal block verbatim, hints included:
    assert "halogen: no checkpoint at /models/ghost.hgn" in out
    assert "mount it:" in out
    assert "or point:" in out
    assert "full log: runners/crash.log" in out
    # noise and the earlier informational halogen: note stay in the log:
    assert "loading model, please wait" not in out
    assert "oom_score_adj" not in out
    # the stub's own trailing lines are noise too:
    assert "container gone" not in out


def test_non_engine_death_falls_back_to_last_lines(hctl, make, ws):
    make("crash", crash=True)
    write_log(ws, "crash",
              "Trying to pull image...\n"
              "Error: unable to find image 'nope:1' locally\n"
              "pull access denied\n")
    r = hctl("start", "crash")
    out = r.stdout + r.stderr
    assert r.returncode == 1
    assert "pull access denied" in out
    assert "full log: runners/crash.log" in out


def test_empty_log_keeps_plain_pointer(hctl, make, ws):
    make("crash", crash=True)  # stub starts from a clean slate
    (ws / "runners" / "crash.log").write_text("")
    r = hctl("start", "crash")
    out = r.stdout + r.stderr
    assert r.returncode == 1
    assert "ended in state failed" in out
    # stub did write its own two lines; the message stays framed, never
    # a full-log dump beyond the fallback window
    assert "full log: runners/crash.log" in out
