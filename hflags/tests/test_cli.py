"""CLI round trip: update -> catalog -> every read verb, plus refusal paths.

Inherited invariant (from the original get-flags): a parse that yields zero
flags must NEVER overwrite a good catalog - an upstream docs restructure
has to fail loudly, not silently empty the flag picker.
"""
import json


def updated(hflags, flags_md_file):
    r = hflags("update", "--from", flags_md_file)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "3 flags" in r.stdout


def test_update_from_file_and_info(hflags, ws, flags_md_file):
    updated(hflags, flags_md_file)
    doc = json.loads((ws / "flags.json").read_text())
    assert doc["schema"] == 1
    assert {f["flag"] for f in doc["flags"]} == {
        "HALOGEN_CTX", "HALOGEN_TEMPERATURE", "HALOGEN_API_PORT"}
    r = hflags("info")
    assert r.returncode == 0
    assert "fetched_at:" in r.stdout and "flags: 3" in r.stdout


def test_update_empty_parse_refuses_overwrite(hflags, ws, tmp_path):
    # missing file: refused before parsing, catalog stays untouched
    r = hflags("update", "--from", tmp_path / "does-not-exist.md")
    assert r.returncode == 1 and "cannot read" in r.stdout
    updated(hflags, ws / "FLAGS.md")  # establish a good catalog
    # now a real file with no parsable tables
    junk = tmp_path / "junk.md"
    junk.write_text("# nothing\nno tables here\n")
    r = hflags("update", "--from", junk)
    assert r.returncode == 1
    assert "refusing to overwrite" in r.stdout
    # the good catalog survives the failed update
    assert (ws / "flags.json").is_file()


def test_list_search_show_default_sections(hflags, flags_md_file):
    updated(hflags, flags_md_file)
    r = hflags("list")
    assert r.returncode == 0
    assert r.stdout.split() == [
        "HALOGEN_CTX", "HALOGEN_TEMPERATURE", "HALOGEN_API_PORT"]

    r = hflags("search", "temperature")
    assert r.returncode == 0 and "HALOGEN_TEMPERATURE" in r.stdout

    r = hflags("search", "container")
    assert "HALOGEN_API_PORT" in r.stdout

    r = hflags("show", "halogen_ctx")  # case-insensitive lookup
    entry = json.loads(r.stdout)
    assert entry["default"] == "262144" and entry["section"] == "Core"

    r = hflags("default", "HALOGEN_API_PORT")
    assert r.stdout.strip() == "8731"

    r = hflags("list", "--section", "api")
    assert r.stdout.split() == ["HALOGEN_API_PORT"]

    r = hflags("sections")
    assert "Core\t2" in r.stdout and "API\t1" in r.stdout


def test_show_unknown_lists_close_matches(hflags, flags_md_file):
    updated(hflags, flags_md_file)
    r = hflags("show", "HALOGEN_CTXT")
    assert r.returncode == 1
    assert "closest" in r.stdout and "HALOGEN_CTX" in r.stdout


def test_reads_before_update_fail_actionably(hflags, tmp_path):
    """A consumer (hprofile) must get 'run hflags update', never an empty
    silent success."""
    r = hflags("list", env_extra={"HCFG_WORKSPACE": str(tmp_path / "fresh")})
    assert r.returncode == 1
    assert "hflags update" in r.stdout


def test_corrupt_catalog_refuses(hflags, ws, flags_md_file):
    (ws / "flags.json").write_text("{not json")
    r = hflags("list")
    assert r.returncode == 1
    assert "not valid JSON" in r.stdout


def test_newer_schema_version_refuses(hflags, ws, flags_md_file):
    updated(hflags, flags_md_file)
    path = ws / "flags.json"
    doc = json.loads(path.read_text())
    doc["schema"] = 99
    path.write_text(json.dumps(doc))
    r = hflags("list")
    assert r.returncode == 1
    assert "schema 99" in r.stdout


def test_pick_numbered_fallback(hflags, ws, flags_md_file, monkeypatch):
    """Without fzf the picker degrades to a numbered stdin prompt; `--json`
    keeps stdout clean (machine contract used by hprofile's delegation)."""
    updated(hflags, flags_md_file)
    monkeypatch.setenv("PATH", "/nonexistent")  # hide fzf
    r = hflags("pick", "--json", stdin="1\n")
    assert r.returncode == 0
    entry = json.loads(r.stdout)
    assert entry["flag"] == "HALOGEN_CTX"
    # flag name input works too; EOF (no tty) cancels with rc 130
    r = hflags("pick", "--json", stdin="HALOGEN_API_PORT\n")
    assert json.loads(r.stdout)["flag"] == "HALOGEN_API_PORT"
    r = hflags("pick", "--json", stdin="")
    assert r.returncode == 130
