"""Exporter tests: the generated runner is standalone, compiles, hardens
the container, and its relay follows HALOGEN_API_PORT (the flag is the
lever)."""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest

from hprofile import runner_gen


def make_profile(hp, name="exp"):
    r = hp("create", name)
    assert r.returncode == 0, r.stdout
    # pin the port: create autopicks past busy ports on the test host,
    # and the dry-run assertions below check a fixed value
    assert hp("set-option", name, "port", "8731").returncode == 0
    return name


def export(hp, ws, name):
    r = hp("write", name)
    assert r.returncode == 0, r.stdout + r.stderr
    return ws / "runners" / f"{name}_runner.py"


def test_write_exports_compiling_standalone_runner(hp, ws):
    make_profile(hp)
    runner = export(hp, ws, "exp")
    source = runner.read_text()
    compile(source, str(runner), "exec")  # syntax gate hctl also applies
    assert "CONFIG = json.loads(" in source  # config baked in, stdlib only


def test_generated_runner_dry_run_prints_hardened_command(hp, ws):
    make_profile(hp)
    runner = export(hp, ws, "exp")
    proc = subprocess.run([sys.executable, str(runner), "--dry-run"],
                          capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    out = proc.stdout
    assert "--network none" in out
    assert "cap-drop" in out and "no-new-privileges" in out
    assert ":/models:ro" in out
    assert "relay 0.0.0.0:8731 -> container loopback :8731" in out
    assert "--name halogen-exp-" in out  # unique name per run (hex at run time)


def set_api_port(hp, name, port):
    """HALOGEN_API_PORT may already be active depending on local config
    (seed flags) - set-flag when it is, add-flag when it is not."""
    r = hp("add-flag", name, "HALOGEN_API_PORT", port)
    if r.returncode != 0:
        assert hp("set-flag", name, "HALOGEN_API_PORT", port).returncode == 0


def baked_config(runner_path):
    """Parse the CONFIG JSON out of a generated runner (it is embedded as a
    json.loads("...") string so the runner stays a plain stdlib script)."""
    import re
    text = Path(runner_path).read_text()
    m = re.search(r"CONFIG = json\.loads\((\".*\")\)", text)
    assert m, "no baked CONFIG line found"
    return json.loads(json.loads(m.group(1)))


def test_relay_target_follows_halogen_api_port_flag(hp, ws):
    """Inherited doctrine: the container-side port belongs to halogen;
    the flag is the lever, the profile port is only the fallback."""
    make_profile(hp)
    set_api_port(hp, "exp", "9100")
    runner = export(hp, ws, "exp")
    assert baked_config(runner)["relay_port"] == "9100"
    proc = subprocess.run([sys.executable, str(runner), "--dry-run"],
                          capture_output=True, text=True, timeout=30)
    assert "container loopback :9100" in proc.stdout


def test_nonnumeric_api_port_warns_and_falls_back(hp):
    make_profile(hp)
    set_api_port(hp, "exp", "not-a-port")
    r = hp("write", "exp")
    assert r.returncode == 0
    assert "warning" in r.stdout and "8731" in r.stdout
    r = hp("show-command", "exp")
    assert "warning" in r.stdout  # preview and export can never disagree


def test_required_options_cannot_be_removed(hp):
    make_profile(hp)
    r = hp("rm-option", "exp", "port")
    assert r.returncode == 1 and "required" in r.stdout


def test_write_fails_cleanly_on_tampered_profile(hp, ws):
    """An externally broken profile (required field removed behind hprofile's
    back) makes the export fail with one actionable line, no traceback."""
    make_profile(hp)
    path = ws / "profiles" / "exp.json"
    prof = json.loads(path.read_text())
    prof["options"] = [o for o in prof["options"] if o["key"] != "port"]
    path.write_text(json.dumps(prof))
    r = hp("write", "exp")
    assert r.returncode == 1
    assert "missing required field port" in r.stdout


def _rm_opt_containing(hp, name, needle):
    """Remove every option whose row mentions `needle` (by INDEX - dashed
    keys alone are ambiguous when repeated, which is the whole point)."""
    while True:
        lines = hp("list-options", name).stdout.splitlines()
        hits = [ln.split(":")[0] for ln in lines if needle in ln]
        if not hits:
            return
        assert hp("rm-option", name, hits[0]).returncode == 0


def test_hardening_baseline_survives_option_removal(hp, ws):
    """key-only baseline detection silently loses hardening
    in the likeliest way - keeping `--security-opt seccomp=unconfined` while
    removing only the no-new-privileges entry must still re-add
    no-new-privileges (value-aware baseline)."""
    make_profile(hp)
    _rm_opt_containing(hp, "exp", "no-new-privileges")
    _rm_opt_containing(hp, "exp", "--network")
    runner = export(hp, ws, "exp")
    dry = subprocess.run([sys.executable, str(runner), "--dry-run"],
                         capture_output=True, text=True).stdout
    assert dry.count("no-new-privileges") == 1   # baseline re-added exactly once
    assert "seccomp=unconfined" in dry           # the surviving option untouched
    assert "--network none" in dry
    assert "--security-opt no-new-privileges" in hp("show-command", "exp").stdout


def test_network_override_is_never_duplicated(hp, ws):
    """`--network=host` (podman-canonical single-token spelling) is an
    explicit override: the baseline must recognize it and stay out - not
    append a conflicting second --network flag."""
    make_profile(hp)
    _rm_opt_containing(hp, "exp", "--network")
    assert hp("add-option", "exp", "--network=host").returncode == 0
    runner = export(hp, ws, "exp")
    dry = subprocess.run([sys.executable, str(runner), "--dry-run"],
                         capture_output=True, text=True).stdout
    assert "--network=host" in dry
    assert "--network none" not in dry


def test_unrelated_option_value_cannot_silence_hardening(hp, ws):
    """only --security-opt VALUES can express
    no-new-privileges. An unrelated option whose value merely contains the
    phrase must not silence the baseline."""
    make_profile(hp)
    _rm_opt_containing(hp, "exp", "no-new-privileges")
    assert hp("add-option", "exp", "--label",
              "comment=no-new-privileges-not-wanted").returncode == 0
    runner = export(hp, ws, "exp")
    dry = subprocess.run([sys.executable, str(runner), "--dry-run"],
                         capture_output=True, text=True).stdout
    assert "comment=no-new-privileges-not-wanted" in dry   # option kept
    assert "--security-opt no-new-privileges" in dry       # baseline re-added
