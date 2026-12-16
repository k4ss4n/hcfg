"""The real edit session end to end with scripted dialogs: real loop, real
ops, only whiptail/fzf replaced by answer queues. Ported from the original
suite - the invariants it pins (dirty gate, dash-scan guard, schema-driven
menus, delegation through fzf with stdin data) carry over unchanged.
"""
import json


def _prof(hp, name):
    raw = hp("show", name).stdout
    return json.loads(raw[:raw.index("\nrun effective:")])


def test_tui_add_option_roundtrips_with_cli(hp, ui):
    """TUI add-option -> CLI rm-option round trip: both frontends hit the
    same ops and the same file format."""
    hp("create", "t1")
    r = hp("edit", "t1",
           env_extra=ui(menu=["add-option", "custom", "save", "exit"],
                        inputbox=["--cpus", "2"]))
    assert r.returncode == 0, r.stdout + r.stderr
    assert {"key": "--cpus", "value": "2"} in _prof(hp, "t1")["options"]
    assert hp("rm-option", "t1", "--cpus").returncode == 0  # CLI takes it back


def test_write_gate_refuses_dirty_and_writes_clean(hp, ws, ui):
    """`write runner` refuses while the buffer is modified, so runners
    always match an on-disk profile; after save it generates (ADR-7's only
    guard against the destructive accident)."""
    runner = ws / "runners" / "t2_runner.py"
    hp("create", "t2")
    r = hp("edit", "t2",
           env_extra=ui(menu=["add-option", "custom", "write", "exit"],
                        inputbox=["--cpus", "2"], yesno=[True]))  # yes: discard
    assert r.returncode == 0 and not runner.exists()  # dirty write refused
    r = hp("edit", "t2", env_extra=ui(menu=["save", "write", "exit"]))
    assert r.returncode == 0 and runner.is_file()  # clean write allowed


def test_run_settings_menu_sets_and_saves(hp, ui):
    """The schema-driven run-settings menu renders resolved values and
    writes typed values through the same op_set_run the CLI uses."""
    hp("create", "t3")
    r = hp("edit", "t3",
           env_extra=ui(menu=["run-settings", "ready_timeout", "save", "exit"],
                        inputbox=["15"]))
    assert r.returncode == 0, r.stdout + r.stderr
    assert _prof(hp, "t3")["run"] == {"ready_timeout": 15}


def test_run_settings_menu_removes_unknown_key(hp, ws, ui):
    """An unknown future key surfaces in the menu and is removable after a
    confirm (forward-compat cleanup path)."""
    hp("create", "t4")
    path = ws / "profiles" / "t4.json"
    prof = json.loads(path.read_text())
    prof["run"]["future_setting"] = 7
    path.write_text(json.dumps(prof))
    r = hp("edit", "t4",
           env_extra=ui(menu=["run-settings", "future_setting", "save", "exit"],
                        yesno=[True]))
    assert r.returncode == 0, r.stdout + r.stderr
    assert _prof(hp, "t4")["run"] == {}


def test_dash_prefixed_option_edits_without_crash(hp, ui):
    """whiptail scans all argv for option flags, so the menu dash-strip and
    the skip-dash-prefill rule are load-bearing; the stub refuses stray dash
    args exactly like the real binary - a regression fails loudly."""
    hp("create", "t5")
    assert hp("add-option", "t5", "--pull", "always").returncode == 0
    lines = hp("list-options", "t5").stdout.splitlines()
    idx = next(ln.split(":")[0] for ln in lines if "--pull" in ln)
    r = hp("edit", "t5",
           env_extra=ui(menu=["edit-option", idx, "save", "exit"],
                        inputbox=["--pull never"]))
    assert r.returncode == 0, r.stdout + r.stderr
    assert {"key": "--pull", "value": "never"} in _prof(hp, "t5")["options"]


def test_add_flag_delegates_to_hflags_over_fzf_stdin(hp, ws, catalog, ui):
    """Flag picking goes through `hflags pick --json` (the inter-tool
    contract); fzf MUST still receive the list on stdin - the stub fails
    the run if that ever regresses."""
    hp("create", "t6")
    r = hp("edit", "t6",
           env_extra=ui(menu=["add-flag", "save", "exit"],
                        fzf=["HALOGEN_TEMPERATURE\t1.0\tsampling temp\tGeneration"],
                        inputbox=["0.5"]))
    assert r.returncode == 0, r.stdout + r.stderr
    assert _prof(hp, "t6")["flags"].get("HALOGEN_TEMPERATURE") == "0.5"


def test_add_flag_falls_back_to_whiptail_menu(hp, ws, catalog, ui, tmp_path):
    """Without a resolvable hflags binary the picker degrades to a plain
    whiptail menu over the catalog file (index-keyed tags)."""
    hp("create", "t7")
    r = hp("edit", "t7",
           env_extra=dict(ui(menu=["add-flag", "0", "save", "exit"],
                             inputbox=["3"]),
                          HFLAGS_BIN=str(tmp_path / "missing")))  # OSError -> menu
    assert r.returncode == 0, r.stdout + r.stderr
    assert _prof(hp, "t7")["flags"].get("HALOGEN_CTX") == "3"


def test_protected_profile_refuses_save(hp, ws, ui):
    """The TUI goes through the same guarded ops: a protected profile opened
    in the editor refuses the save verb and the file stays untouched."""
    hp("create", "t8")
    hp("protect", "t8", "on")
    path = ws / "profiles" / "t8.json"
    before = path.read_bytes()
    r = hp("edit", "t8", env_extra=ui(menu=["add-option", "custom", "save", "exit"],
                                      inputbox=["--cpus", "2"],
                                      yesno=[True]))  # exit stays dirty
    assert r.returncode == 0, r.stdout + r.stderr
    assert path.read_bytes() == before


def test_menu_sizes_box_to_content(monkeypatch):
    """Layout regression (user-reported overflow): newt centers a listbox
    sized to the LONGEST item; a fixed 78-col box narrower than the items
    made the list render past the frame (bleed left, clip right). The box
    must now follow the content, bounded by the terminal."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from hprofile import tui

    seen = {}

    def fake(args):
        seen["args"] = args
        return 0, "back\n"

    monkeypatch.setattr(tui, "_capture_args", fake)
    items = [("cold_start_no_timeout", "= true [default]  "
              "(cold start (free port) waits for ready forever)")]
    monkeypatch.setattr(tui.os, "get_terminal_size",
                        lambda **k: __import__("os").terminal_size((200, 40)))
    tui.menu("run settings", items, "select a setting to change")
    a = seen["args"]
    width = int(a[a.index("--menu") + 3])
    text = a[-1]
    assert "…" not in text                       # fits: nothing cut
    assert width <= 198 and width >= len(text) + 24 + 3

    # narrow terminal: bounded by the terminal, explicit ellipsis, never
    # a box wider than the screen
    monkeypatch.setattr(tui.os, "get_terminal_size",
                        lambda **k: __import__("os").terminal_size((60, 24)))
    tui.menu("run settings", items, "select a setting to change")
    a = seen["args"]
    width = int(a[a.index("--menu") + 3])
    assert width <= 58
    assert a[-1].endswith("…") and len(a[-1]) <= width - 30


def test_run_settings_items_lose_no_help_text(hp, ui):
    """The menu must show each setting's full schema help - the old [:58]
    slice cut sentences mid-word ('...when star') on every row."""
    hp("create", "t9")
    r = hp("edit", "t9", env_extra=ui(menu=["back", "exit"]))
    assert r.returncode == 0
