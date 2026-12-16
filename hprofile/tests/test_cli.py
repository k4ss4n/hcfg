"""Headless CLI contract: one result line, exit 0/1, identical ops to the
TUI. This is also the contract the hctl-mcp bridge consumes, so the exit
codes and the single-line outputs are pinned here."""
import json

import pytest


def prof_of(hp, name):
    raw = hp("show", name).stdout
    return json.loads(raw[:raw.index("\nrun effective:")])


def test_init_is_idempotent_and_bootstraps(hp, ws):
    r = hp("init")
    assert r.returncode == 0 and "config: created" in r.stdout
    assert "profile: saved" in r.stdout
    assert (ws / "config" / "hprofile.json").is_file()
    assert (ws / "profiles" / "default.json").is_file()
    r = hp("init")  # second run keeps everything it found
    assert r.returncode == 0 and "kept existing" in r.stdout \
        and "none created" in r.stdout


def test_cli_contract_shapes(hp):
    r = hp("create", "c1")
    assert r.returncode == 0 and r.stdout.startswith("create:") and "\n" not in r.stdout.strip()
    r = hp("add-flag", "c1", "HALOGEN_X", "1")
    assert r.returncode == 0 and r.stdout.startswith("add-flag:")
    assert r.stdout.strip().count("\n") == 0  # the one-line contract
    r = hp("show", "c1")
    prof = json.loads(r.stdout[:r.stdout.index("\nrun effective:")])
    assert prof["flags"]["HALOGEN_X"] == "1"
    assert "run effective:" in r.stdout and "viewer=true (default)" in r.stdout


def test_unknown_profile_is_clean_error(hp):
    r = hp("show", "ghost")
    assert r.returncode == 1 and "not found" in r.stdout
    r = hp("add-flag", "ghost", "X")
    assert r.returncode == 1


@pytest.mark.parametrize("verb,args", [
    ("set-flag", ("missing", "K", "V")),
    ("set-run", ("missing", "viewer", "x")),
    ("set-option", ("missing", "0", "k")),
])
def test_mutation_verbs_fail_on_missing_profile(hp, verb, args):
    assert hp(verb, *args).returncode == 1


def test_copy_rename_delete_flow(hp):
    hp("create", "a")
    assert hp("copy", "a", "b").returncode == 0
    assert hp("copy", "a", "b").returncode == 1  # never overwrites
    assert hp("rename", "b", "c").returncode == 0
    assert "c" in hp("list").stdout.split()
    assert hp("delete", "c").returncode == 1  # needs --yes
    assert hp("delete", "c", "--yes").returncode == 0
    assert "c" not in hp("list").stdout.split()


def test_protect_round_trip(hp):
    hp("create", "g")
    assert hp("protect", "g", "on").returncode == 0
    assert hp("add-flag", "g", "X", "1").returncode == 1
    assert hp("protect", "g", "state").returncode == 0
    assert "protected" in hp("protect", "g", "state").stdout
    assert hp("protect", "g", "off").returncode == 0
    assert hp("add-flag", "g", "X", "1").returncode == 0


def test_create_from_existing_profile(hp):
    hp("create", "src")
    hp("add-flag", "src", "HALOGEN_CTX", "42")
    assert hp("create", "clone", "--from", "src").returncode == 0
    assert prof_of(hp, "clone")["flags"]["HALOGEN_CTX"] == "42"


def test_option_identity_via_index_and_unique_key(hp):
    hp("create", "o")
    assert hp("add-option", "o", "--cpus", "2").returncode == 0
    # value-only edit: the key survives, only the value changes
    assert hp("set-option", "o", "--cpus", "4").returncode == 0
    lines = hp("list-options", "o").stdout.splitlines()
    row = next(ln for ln in lines if "--cpus" in ln)
    assert "--cpus" in row and "4" in row and "2" not in row
    idx = row.split(":")[0]
    assert hp("rm-option", "o", idx).returncode == 0  # by list index
    assert not any("--cpus" in ln for ln in hp("list-options", "o").stdout.splitlines())
    assert hp("rm-option", "o", "no-such-key").returncode == 1


def test_run_settings_verbs(hp):
    hp("create", "s")
    assert hp("set-run", "s", "ready_timeout", "300").returncode == 0
    assert hp("set-run", "s", "ready_timeout", "1").returncode == 1
    assert hp("set-run", "s", "not_a_setting", "1").returncode == 1
    out = hp("show-run", "s").stdout
    assert "ready_timeout=300" in out and "viewer=true (default)" in out
    assert hp("rm-run", "s", "ready_timeout").returncode == 0
    assert "ready_timeout=120 (default)" in hp("show-run", "s").stdout


def test_show_command_preview_matches_runner_export(hp, ws):
    """show-command and the runner's own --dry-run describe the same
    command (shared builder, no drift between preview and artifact)."""
    import subprocess
    import sys
    hp("create", "sc")
    hp("add-flag", "sc", "HALOGEN_CTX", "7")
    preview = hp("show-command", "sc").stdout
    hp("write", "sc")
    runner = ws / "runners" / "sc_runner.py"
    dry = subprocess.run([sys.executable, str(runner), "--dry-run"],
                         capture_output=True, text=True).stdout
    for token in ("-e", "HALOGEN_CTX=7", "--network none"):
        assert token in preview
        assert token in dry


def test_protect_name_cannot_escape_profiles_dir(hp, ws):
    """Review pin: `protect` once wrote profile_path(raw_name) - the one
    mutation that skipped sanitize_name. Traversal names get sanitized like
    everywhere else (basename extraction), never a path outside profiles/."""
    hp("create", "vic")
    assert hp("protect", "../../vic", "on").returncode == 0
    assert prof_of(hp, "vic")["protected"] is True
    assert not (ws.parent / "vic.json").exists()
    r = hp("protect", "../../no-such", "on")
    assert r.returncode == 1 and "not found" in r.stdout
