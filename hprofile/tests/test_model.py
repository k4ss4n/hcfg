"""Profile model tests: names, storage rules, and the pure ops shared by
both frontends (the CLI and the TUI call exactly these)."""
import sys

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))

import pytest

from hcfg import workspace as ws_mod

from hprofile import config as config_mod, model


@pytest.fixture
def w(ws):
    return ws_mod.Workspace(ws)


def make(w, name="p1", **kw):
    prof = model.blank_profile(name, config_mod.load(w))
    prof.update(kw)
    model.copy(w, name, prof)
    return model.load(w, name)


# --- names -------------------------------------------------------------------

@pytest.mark.parametrize("raw,want", [
    ("foo", "foo"), ("foo.json", "foo"), ("foo.rjs", "foo"),
    ("./profiles/foo.json", "foo"),
    ("a/../b", "b"),  # basename extraction is the defence: it lands on "b"
    ("foo bar", None), ("..", None), ("", None),
])
def test_sanitize_name(raw, want):
    assert model.sanitize_name(raw) == want


# --- storage rules -------------------------------------------------------------

def test_create_copy_never_overwrites(w):
    assert model.copy(w, "a", model.blank_profile("a", config_mod.load(w)))[0]
    ok, msg = model.copy(w, "a", model.blank_profile("a", config_mod.load(w)))
    assert not ok and "already exists" in msg


def test_protected_refuses_mutation_but_allows_copy_and_unprotect(w):
    prof = make(w, "guard")
    assert model.set_protected(w, "guard", True)[0]
    assert not model.save(w, "guard", prof)[0]
    assert not model.rename(w, "guard", "gone", prof)[0]
    assert not model.delete(w, "guard")[0]
    assert model.copy(w, "guard-copy", model.load(w, "guard"))[0]
    assert model.load(w, "guard-copy").get("protected") is False
    assert model.set_protected(w, "guard", False)[0]
    assert model.save(w, "guard", prof)[0]


def test_rename_moves_the_file(w):
    make(w, "old")
    ok, _ = model.rename(w, "old", "new", model.load(w, "old"))
    assert ok
    assert (w.profiles_dir / "new.json").is_file()
    assert not (w.profiles_dir / "old.json").exists()


def test_load_validates_structure(w):
    make(w, "bad")
    path = w.profiles_dir / "bad.json"
    path.write_text('{"name": "bad", "options": "not a list"}')
    prof, err = model.load_checked(w, "bad")
    assert prof is None and "options" in err
    path.write_text('{"options": [], "run": {"ready_timeout": "nonsense"}}')
    prof, err = model.load_checked(w, "bad")
    assert prof is None and "ready_timeout" in err


# --- ops -----------------------------------------------------------------------

def test_flag_ops_round_trip_with_caution(w):
    prof = make(w, "ops")
    assert model.op_add_flag(prof, "HALOGEN_X", "1")[0]
    assert not model.op_add_flag(prof, "HALOGEN_X", "2")[0]
    assert model.op_set_flag(prof, "HALOGEN_X", "3")[0]
    assert prof["flags"]["HALOGEN_X"] == "3"
    assert model.op_remove_flag(prof, "HALOGEN_X")[0]
    ok, msg = model.op_add_option(prof, "HALOGEN_API_PORT", "9999")
    assert ok and "flag, not an option" in msg  # caution, never a refusal


def test_option_identity_and_required_guard(w):
    prof = make(w, "opts")
    port_idx = next(i for i, e in enumerate(prof["options"]) if e["key"] == "port")
    assert not model.op_remove_option(prof, "port")[0]      # required key
    assert not model.op_remove_option(prof, str(port_idx))[0]  # same via index
    assert model.op_add_option(prof, "--cpus", "2")[0]
    ok, _ = model.op_remove_option(prof, "--cpus")          # unique key
    assert ok
    ok, msg = model.option_index(prof, "nonexistent")
    assert ok is None and "no option" in msg


def test_set_run_is_typed(w):
    prof = make(w, "run")
    assert model.op_set_run(prof, "viewer", "false")[0]
    assert prof["run"]["viewer"] is False
    assert model.op_set_run(prof, "ready_timeout", "30")[0]
    assert prof["run"]["ready_timeout"] == 30
    assert not model.op_set_run(prof, "ready_timeout", "2")[0]   # below min
    assert not model.op_set_run(prof, "nope", "1")[0]            # unknown key
    assert model.op_rm_run(prof, "viewer")[0]
    assert "viewer" not in prof["run"]


# --- config ----------------------------------------------------------------------

def test_config_placeholder_drop(ws):
    """Entries conditioned on local hardware ({accel_device}, {xrt_dir})
    are skipped when the config leaves those empty - no machine knowledge
    in code."""
    w = ws_mod.Workspace(ws)
    cfg = config_mod.load(w)
    assert ["--device", "{accel_device}"] not in cfg["curated_options"]
    cfg2 = config_mod.load(w)
    cfg2["accel_device"] = "/dev/accel/accel0"
    cfg2["curated_options"] = config_mod.BUILTIN_CURATED_OPTIONS + [
        ["--device", "{accel_device}"], ["-v", "{xrt_dir}:/x:ro"]]
    opts = config_mod._substitute_placeholders(cfg2)
    assert ["--device", "/dev/accel/accel0"] in opts
    assert ["-v", "{xrt_dir}:/x:ro"] not in opts  # xrt_dir still empty


def test_blank_profile_seeds_from_config(ws):
    import json
    w = ws_mod.Workspace(ws)
    w.ensure(w.config_file("hprofile", env="HPROFILE_CONFIG").parent)
    w.config_file("hprofile", env="HPROFILE_CONFIG").write_text(json.dumps({
        "image": "example.org/img:v1", "models_dir": "/srv/models",
        "default_flags": {"HALOGEN_CTX": "1"}}))
    cfg = config_mod.load(w)
    prof = model.blank_profile("seeded", cfg)
    meta = model.runner_meta(prof)
    assert meta["image"] == "example.org/img:v1"
    assert meta["models_dir"] == "/srv/models"
    assert prof["flags"] == {"HALOGEN_CTX": "1"}


def test_autopick_port_skips_busy_ports():
    """Seeding on a host that already serves the default port must move to
    the next free one and say so; a free port is left untouched."""
    import socket
    with socket.socket() as busy:
        busy.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        busy.bind(("", 0))
        busy.listen(1)
        port = busy.getsockname()[1]
        prof = {"options": [{"key": "port", "value": str(port)}]}
        note = model.autopick_port(prof)
        assert note and "busy" in note
        picked = next(e for e in prof["options"] if e["key"] == "port")["value"]
        assert port < int(picked) <= port + 50
        assert model.port_free(int(picked))
    # the base port is free again now: untouched, no note
    prof = {"options": [{"key": "port", "value": str(port)}]}
    assert model.autopick_port(prof) is None
    assert prof["options"][0]["value"] == str(port)
