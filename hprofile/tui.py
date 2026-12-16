"""whiptail dialog wrappers (menus, inputs, boxes). fzf is NOT used here -
flag picking is delegated to hflags (picker.py).

Proven plumbing inherited from the original tool (regressions are pinned in
tests/tui):
- whiptail runs --nocancel; every flow exits via an explicit back/exit item
  or ESC (rc != 0). A fast whiptail death (< 0.4 s) means the binary is
  broken/misused, not the user aborting - that raises so the caller can
  report instead of silently looping.
- selections come back via --output-fd on a socketpair: newt with a PIPED
  stdout hangs silently on some real terminals. The socketpair keeps the
  dialog's tty handling untouched.
- whiptail scans EVERY argument for option flags: a menu item or input
  prefill starting with '-' aborts it ("unknown option"). Display text gets
  leading dashes stripped; selection stays keyed on the tag.
"""
from __future__ import annotations

import os
import shlex
import socket
import subprocess
import time
import textwrap

WHIPTAIL = "whiptail"

# Matrix theme: green on black (HCFG_MATRIX=0 opts out). This libnewt's
# NEWT_COLORS parser supports exactly 6 elements (border, compactbutton,
# root, shadow, title, window); anything else is silently skipped.
MATRIX = os.environ.get("HCFG_MATRIX", "1") != "0"
MATRIX_WHIPTAIL = ":".join(
    f"{elem}=color46,color16"
    for elem in ("root", "border", "window", "title", "compactbutton")
) + ":shadow=colorblack,colorblack"


def _env():
    """whiptail needs TERM; supply a sane default when the parent lacks it."""
    env = dict(os.environ)
    env.setdefault("TERM", "xterm-256color")
    if MATRIX:
        env.setdefault("NEWT_COLORS", MATRIX_WHIPTAIL)
    return env


def _capture_args(args):
    """Run whiptail with its UI on the real tty; capture the selection on a
    socketpair fd (--output-fd). Returns (returncode, output)."""
    s1, s2 = socket.socketpair()
    try:
        fd = s2.fileno()
        proc = subprocess.run(args + ["--output-fd", str(fd)],
                              pass_fds=(fd,), env=_env())
        s2.close()
        s1.settimeout(1.0)
        chunks = []
        try:
            while True:
                data = s1.recv(4096)
                if not data:
                    break
                chunks.append(data)
        except (TimeoutError, socket.timeout, ConnectionResetError):
            pass
        return proc.returncode, b"".join(chunks).decode(errors="replace")
    finally:
        s1.close()
        s2.close()


def _term_size():
    try:
        cols, rows = os.get_terminal_size()
    except OSError:
        cols, rows = 80, 24
    return max(rows, 12), max(cols, 40)


def menu(title, items, prompt=""):
    """items: list of (tag, text). Returns the selected tag, None on abort.

    Sizing rule (learned the hard way): newt sizes its listbox to the
    LONGEST item and centers it in the box. A box narrower than the
    longest item does not clip gracefully - the list renders wider than
    the frame (bleeding past the left border, cut at the right one), so
    the box is sized to the content instead, bounded by the terminal.
    Text that cannot fit even then gets an explicit ellipsis; silent
    mid-word truncation is a bug, not a layout."""
    rows, cols = _term_size()
    tag_w = max((len(str(t)) for t, _ in items), default=0)
    longest = max((tag_w + 3 + len(text) for _, text in items), default=0)
    longest = max(longest, len(prompt))
    width = max(40, min(longest + 6, cols - 2))
    avail = max(10, width - 6 - tag_w - 3)
    # a prompt longer than the box wraps onto extra lines: give them room
    extra = len(prompt) // max(width - 2, 1)
    height = min(rows, len(items) + 8 + extra)
    menu_h = max(1, len(items))
    args = [WHIPTAIL, "--title", title, "--nocancel",
            "--menu", prompt, str(height), str(width), str(menu_h)]
    for tag, text in items:
        while text.startswith("-"):
            text = text[1:]  # dash-scan guard (see module docstring)
        if len(text) > avail:
            text = text[:avail - 1] + "…"
        args += [tag, text]
    start = time.monotonic()
    rc, out = _capture_args(args)
    if rc != 0 and time.monotonic() - start < 0.4:
        raise RuntimeError("whiptail failed immediately (see message above)")
    return out.strip() if rc == 0 else None


def inputbox(title, prompt, default=""):
    args = [WHIPTAIL, "--title", title, "--nocancel",
            "--inputbox", prompt, "10", "78"]
    if default:
        args.append(default)
    start = time.monotonic()
    rc, out = _capture_args(args)
    if rc != 0 and time.monotonic() - start < 0.4:
        raise RuntimeError("whiptail failed immediately (see message above)")
    return out.strip() if rc == 0 else None


def msgbox(title, text):
    args = [WHIPTAIL, "--title", title, "--nocancel",
            "--msgbox", text, "15", "78"]
    subprocess.run(args, env=_env())


def confirm(title, text):
    args = [WHIPTAIL, "--title", title, "--yesno", text, "8", "78"]
    return subprocess.run(args, env=_env()).returncode == 0


def flow_preview(header, units, footer):
    """Pack arg-group units into flowing lines at terminal width (each unit
    stays intact); footer prose is word-wrapped."""
    cols = _term_size()[1]
    limit = cols - 7
    lines = [header]
    cur = ""
    for unit in units:
        if not cur:
            cur = unit
        elif len(cur) + 1 + len(unit) <= limit:
            cur += " " + unit
        else:
            lines.append("  " + cur)
            cur = unit
    if cur:
        lines.append("  " + cur)
    lines.append("")
    lines += textwrap.wrap(footer, max(limit, 40))
    return "\n".join(lines)


def textbox(title, text):
    """Scrollable textbox via a temp file (long command previews), sized to
    the content, clamped to the terminal."""
    import tempfile
    fd, path = tempfile.mkstemp(prefix="hprofile-preview-", suffix=".txt")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
        rows, cols = _term_size()
        lines = text.splitlines() or [""]
        want_h = len(lines) + 6
        want_w = max(len(ln) for ln in lines) + 4
        height = max(10, min(want_h, rows - 1))
        width = max(40, min(want_w, cols - 1))
        proc = subprocess.run([WHIPTAIL, "--title", title, "--textbox", path,
                               str(height), str(width)], env=_env())
        if proc.returncode not in (0, 1, 255):
            msgbox(title, text)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
