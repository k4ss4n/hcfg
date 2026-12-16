"""catalog read/write contract pins (see also test_cli.py end-to-end)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hflags import catalog




def test_flag_names_outside_the_schema_alphabet_are_rejected(tmp_path):
    """Review carry-over pin: consumers (fzf {1} preview, argv builders)
    treat flag names as safe tokens BECAUSE the catalog read enforces the
    schema alphabet - a hand-edited or hostile catalog cannot smuggle
    shell-active names into those consumers."""
    good = [{"flag": "HALOGEN_X", "default": "", "description": "d",
             "section": "s"}]
    catalog.write(tmp_path / "ok.json", "src", good)
    assert catalog.read(tmp_path / "ok.json")["flags"][0]["flag"] == "HALOGEN_X"
    for bad_name in ("lower_case", "has space", "semi;cmd", "A" * 5 + "\n",
                     123, None):
        entry = dict(good[0], flag=bad_name)
        catalog.write(tmp_path / "bad.json", "src", [entry])
        try:
            catalog.read(tmp_path / "bad.json")
            raise AssertionError(f"accepted flag name {bad_name!r}")
        except catalog.CatalogError:
            pass
