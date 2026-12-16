"""Interactive flag picking.

fzf is used when present (live preview of default + section + description);
otherwise a plain numbered stdin prompt keeps the tool dependency-free -
below the whiptail/fzf level on purpose: hflags is headless-friendly, and
hprofile owns the whiptail experience for humans.

Proven invariant: fzf MUST receive the list on stdin. With a tty stdin and
no input, real fzf launches fd/find and silently browses the filesystem -
the test stub asserts this never regresses.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile

FZF = "fzf"

# libnewt-free colors: only fzf is styled here (matrix green unless
# HCFG_MATRIX=0 opts out).
MATRIX_FZF = ("bg:#000000,bg+:#0a1a0a,fg:#00ff41,fg+:#66ff88,hl:#00ff41,"
              "header:#00ff41,info:#00b32e,pointer:#00ff41,marker:#00ff41,"
              "spinner:#00ff41,prompt:#00ff41,border:#00ff41,"
              "preview-bg:#000000,preview-fg:#00ff41")


def _matrix_enabled(cfg) -> bool:
    if os.environ.get("HCFG_MATRIX", "") == "0":
        return False
    return bool(cfg.get("matrix_colors", True))


def _pick_fzf(flags: list[dict], matrix: bool) -> dict | None:
    """fzf with a per-line awk preview of the selection. Returns the chosen
    entry or None (cancelled)."""
    by_name = {f["flag"]: f for f in flags}
    rows = ["\t".join(x.replace("\t", " ") for x in
                      [f["flag"], f["default"], f["description"], f["section"]])
            for f in flags]
    data = "\n".join(rows) + "\n"
    prog = ('$1==k { printf "%s\\n\\ndefault: %s\\nsection: %s\\n\\n%s\\n", $1, $2, $4, $3 }')
    with tempfile.NamedTemporaryFile("w", suffix=".tsv", delete=False) as tsv:
        tsv.write(data)
        tsv_path = tsv.name
    try:
        preview = ("awk -F'\\t' -v k='{1}' " + shlex.quote(prog)
                   + " " + shlex.quote(tsv_path))
        args = [FZF, "--prompt", "flag> ", "--delimiter", "\t",
                "--nth", "1", "--with-nth", "1..3", "--preview", preview,
                "--preview-window", "right:55%,wrap", "--tiebreak", "index"]
        if matrix:
            args += ["--color", MATRIX_FZF]
        env = dict(os.environ)
        env.setdefault("TERM", "xterm-256color")
        proc = subprocess.run(args, input=data, stdout=subprocess.PIPE,
                              text=True, env=env)
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        return by_name.get(proc.stdout.splitlines()[0].split("\t", 1)[0])
    finally:
        os.unlink(tsv_path)


def _pick_numbered(flags: list[dict], stream=sys.stdout) -> dict | None:
    """Numbered fallback prompt (no terminal libraries involved). List and
    prompt go to `stream`; callers pass stderr when stdout must stay clean
    for --json output."""
    for i, flag in enumerate(flags, 1):
        default = flag["default"][:40]
        print(f"[{i:>3}] {flag['flag']:<38} {default:<40} ({flag['section']})",
              file=stream)
        if i >= 200:
            print(f"  ... {len(flags) - i} more (use `hflags search` to narrow)",
                  file=stream)
            break
    # prompt goes to the display stream (never stdout when stdout must stay
    # clean for --json); the answer always comes from stdin.
    print("flag> ", end="", file=stream, flush=True)
    answer = sys.stdin.readline()
    if not answer:
        return None
    answer = answer.strip()
    if answer.isdigit() and 1 <= int(answer) <= min(len(flags), 200):
        return flags[int(answer) - 1]
    if answer.upper() in {f["flag"] for f in flags}:
        return next(f for f in flags if f["flag"] == answer.upper())
    return None


def pick(flags: list[dict], cfg, as_json: bool) -> tuple[int, str]:
    """Returns (exit_code, payload-line). 0 + the flag JSON on selection,
    130 + '' on cancel (distinguishes cancel from error for callers)."""
    chosen = None
    if shutil.which(FZF):
        chosen = _pick_fzf(flags, _matrix_enabled(cfg))
    else:
        chosen = _pick_numbered(flags,
                                stream=sys.stderr if as_json else sys.stdout)
    if chosen is None:
        return 130, ""
    if as_json:
        return 0, json.dumps(chosen)
    return 0, (f"{chosen['flag']}={chosen['default']}  "
               f"({chosen['section']}): {chosen['description']}")
