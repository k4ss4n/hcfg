"""hprofile CLI: argparse verbs with the machine contract (one result line,
exit 0 ok / 1 operational error / 2 usage), the same flows the TUI drives.

The hctl-mcp server forwards profile tools to exactly these verbs as a
subprocess (see schemas/README.md), so keep stdout to one line per
mutation verb (`show` prints JSON by design) and keep the exit codes.
"""
from __future__ import annotations

import argparse
import json
import shlex
import sys

from hcfg import settings, workspace as ws_mod

from . import config as config_mod, editor, model, runner_gen


# --- tiny output helpers ----------------------------------------------------

def _done(verb, msg):
    print(f"{verb}: {msg}")
    return 0


def _fail(verb, msg):
    print(f"{verb}: {msg}")
    return 1


def _load(ws, name):
    prof, err = model.load_checked(ws, name)
    if prof is None:
        print(f"error: {err}")
    return prof


def _mutate(ws, verb, name, op, *opargs):
    prof = _load(ws, name)
    if prof is None:
        return 1
    ok, msg = op(prof, *opargs)
    if not ok:
        return _fail(verb, msg)
    ok, msg2 = model.save(ws, name, prof)
    if not ok:
        return _fail(verb, msg2)
    return _done(verb, msg)


# --- read verbs -------------------------------------------------------------

def cmd_list(ws, args):
    for name in model.list_profiles(ws):
        print(name)
    return 0


def cmd_show(ws, args):
    prof = _load(ws, args.name)
    if prof is None:
        return 1
    print(json.dumps(prof, indent=2))
    try:
        resolved, warnings = settings.resolve(prof.get("run"))
    except ValueError as exc:  # load_checked gates this; belt and braces
        return _fail("show", str(exc))
    explicit = prof.get("run") or {}
    parts = []
    table = settings.table()
    for key in table:
        text = settings.text_of(resolved[key])
        if key not in explicit:
            text += " (default)"
        parts.append(f"{key}={text}")
    for key in resolved:
        if key not in table:
            parts.append(f"{key}={resolved[key]!r} (unknown)")
    print(f"run effective: {', '.join(parts)}")
    for warn in warnings:
        print(f"show: warn: {warn}")
    return 0


def cmd_show_command(ws, args):
    prof = _load(ws, args.name)
    if prof is None:
        return 1
    try:
        argv, meta = model.build_argv(prof)
    except ValueError as exc:
        return _fail("show-command", str(exc))
    print(shlex.join(argv))
    relay_port, warn = runner_gen.relay_target(prof)
    if warn:
        print(warn.strip())
    print(f"relay {meta['host']}:{meta['port']} -> container loopback "
          f":{relay_port} (no container network)")
    return 0


def cmd_show_run(ws, args):
    prof = _load(ws, args.name)
    if prof is None:
        return 1
    try:
        resolved, warnings = settings.resolve(prof.get("run"))
    except ValueError as exc:
        return _fail("show-run", str(exc))
    explicit = prof.get("run") or {}
    parts = [f"{k}={settings.text_of(v)}"
             + ("" if k in explicit else " (default)")
             for k, v in resolved.items()]
    print("run effective: " + ", ".join(parts))
    for warn in warnings:
        print(f"show-run: warn: {warn}")
    return 0


def cmd_list_flags(ws, args):
    prof = _load(ws, args.name)
    if prof is None:
        return 1
    for key, value in prof["flags"].items():
        print(f"{key}={value}")
    return 0


def cmd_list_options(ws, args):
    prof = _load(ws, args.name)
    if prof is None:
        return 1
    for i, entry in enumerate(prof["options"]):
        label = entry["key"] + (" " + entry["value"] if entry.get("value") else "")
        print(f"{i}: {label}" + (" [required]" if entry.get("required") else ""))
    return 0


# --- mutation verbs ----------------------------------------------------------

def cmd_create(ws, args):
    name = model.sanitize_name(args.name)
    if name is None:
        return _fail("create", "invalid name (letters, digits, . _ - only, no paths)")
    if model.load(ws, name) is not None:
        return _fail("create", f"profile '{name}' already exists")
    if args.from_profile:
        source = _load(ws, args.from_profile)
        if source is None:
            return 1
        ok, msg = model.copy(ws, name, source)
    else:
        blank = model.blank_profile(name, _config(ws))
        note = model.autopick_port(blank)
        ok, msg = model.copy(ws, name, blank)
        if ok and note:
            msg = f"{msg} ({note})"
    return _fail("create", msg) if not ok else _done("create", msg)


def cmd_copy(ws, args):
    prof = _load(ws, args.name)
    if prof is None:
        return 1
    ok, msg = model.copy(ws, args.new, prof)
    return _fail("copy", msg) if not ok else _done("copy", msg)


def cmd_rename(ws, args):
    prof = _load(ws, args.name)
    if prof is None:
        return 1
    ok, msg = model.rename(ws, args.name, args.new, prof)
    return _fail("rename", msg) if not ok else _done("rename", msg)


def cmd_delete(ws, args):
    if not args.yes:
        return _fail("delete", "refusing without --yes (destructive)")
    ok, msg = model.delete(ws, args.name)
    return _fail("delete", msg) if not ok else _done("delete", msg)


def cmd_protect(ws, args):
    if args.state == "state":
        prof = _load(ws, args.name)
        if prof is None:
            return 1
        return _done("protect", f"profile '{args.name}' is "
                                f"{'protected' if prof.get('protected') else 'unprotected'}")
    ok, msg = model.set_protected(ws, args.name, args.state == "on")
    return _fail("protect", msg) if not ok else _done("protect", msg)


def cmd_add_flag(ws, args):
    return _mutate(ws, "add-flag", args.name, model.op_add_flag,
                   args.key, args.value or "")


def cmd_set_flag(ws, args):
    return _mutate(ws, "set-flag", args.name, model.op_set_flag, args.key, args.value)


def cmd_rm_flag(ws, args):
    return _mutate(ws, "rm-flag", args.name, model.op_remove_flag, args.key)


def cmd_add_option(ws, args):
    return _mutate(ws, "add-option", args.name, model.op_add_option,
                   args.key, args.value)


def cmd_set_option(ws, args):
    return _mutate(ws, "set-option", args.name, model.op_set_value,
                   args.ident, args.value)


def cmd_rm_option(ws, args):
    return _mutate(ws, "rm-option", args.name, model.op_remove_option, args.ident)


def cmd_set_run(ws, args):
    return _mutate(ws, "set-run", args.name, model.op_set_run, args.key, args.value)


def cmd_rm_run(ws, args):
    return _mutate(ws, "rm-run", args.name, model.op_rm_run, args.key)


def cmd_write(ws, args):
    ok, msg = runner_gen.write_runner(ws, args.name)
    print(msg)
    return 0 if ok else 1


# --- setup / TUI --------------------------------------------------------------

def _config(ws) -> dict:
    try:
        cfg = config_mod.load(ws)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        cfg = dict(config_mod.FIELDS)
        return cfg
    for warn in cfg["_warnings"]:
        print(f"warn: {warn}", file=sys.stderr)
    return cfg


def cmd_init(ws, args):
    """Bootstrap the workspace: local config (copied from the tool's
    example, never overwritten) + a first profile. Idempotent."""
    lines = []
    ws.ensure(ws.root, ws.profiles_dir, ws.runners_dir)
    config_path = ws.config_file("hprofile", env="HPROFILE_CONFIG")
    if config_path.is_file():
        lines.append(f"config: kept existing {config_path}")
    else:
        example = config_mod.__file__ and _example_config_text()
        if example:
            config_path.parent.mkdir(parents=True, exist_ok=True)
            config_path.write_text(example)
            lines.append(f"config: created {config_path} (edit it: image, "
                         "models_dir, xrt_dir, seed flags)")
        else:
            lines.append("config: no config.example.json shipped next to the "
                         "tool; using built-in defaults")
    name = args.name or _config(ws)["default_profile"]
    if model.list_profiles(ws):
        lines.append("profiles: profiles already exist, none created")
    else:
        blank = model.blank_profile(name, _config(ws))
        note = model.autopick_port(blank)
        ok, msg = model.copy(ws, name, blank)
        if ok and note:
            msg = f"{msg} ({note})"
        lines.append(f"profile: {msg}" if ok else f"profile: FAILED {msg}")
    for line in lines:
        print(line)
    return 0


def _example_config_text():
    from pathlib import Path
    path = Path(config_mod.__file__).resolve().parents[0] / "config.example.json"
    return path.read_text() if path.is_file() else ""


def cmd_edit(ws, args):
    name = args.name
    if not name:
        names = model.list_profiles(ws)
        if not names:
            return _fail("edit", "no profiles yet - run: hprofile init "
                                 "or hprofile create NAME")
        from . import tui
        name = tui.menu("hprofile edit", [(n, "") for n in names],
                        "select a profile")
        if name is None:
            return 0
    return editor.edit_session(ws, name, _config(ws))


# --- parser -------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hprofile",
        description="runner profile editor + runner exporter. Profiles live in the workspace; local "
                    "machine values come from workspace/config/hprofile.json.")
    parser.add_argument("--workspace", metavar="DIR",
                        help="workspace root (default: $HCFG_WORKSPACE or "
                             "the sibling workspace/ folder)")
    sub = parser.add_subparsers(dest="verb", required=True)

    def verb(name, fn, help_text="", **kw):
        p = sub.add_parser(name, help=help_text, description=help_text or name)
        p.set_defaults(fn=fn)
        return p

    verb("list", cmd_list, "profile names")
    verb("show", cmd_show, "the profile as JSON + effective run settings").add_argument("name")
    verb("show-command", cmd_show_command,
         "the full podman command + relay plan").add_argument("name")
    verb("show-run", cmd_show_run, "effective run settings (defaults marked)").add_argument("name")
    verb("list-flags", cmd_list_flags, "active flags K=V").add_argument("name")
    verb("list-options", cmd_list_options, "options with indices").add_argument("name")

    p = verb("create", cmd_create, "new profile (blank from local config)")
    p.add_argument("name")
    p.add_argument("--from", dest="from_profile", metavar="NAME",
                   help="copy an existing profile instead of blank")
    p = verb("copy", cmd_copy, "copy to a new name (never overwrites)")
    p.add_argument("name"); p.add_argument("new")
    p = verb("rename", cmd_rename, "rename (never overwrites)")
    p.add_argument("name"); p.add_argument("new")
    p = verb("delete", cmd_delete, "delete a profile (requires --yes)")
    p.add_argument("name"); p.add_argument("--yes", action="store_true")
    p = verb("protect", cmd_protect, "read-only guard: on/off/state")
    p.add_argument("name")
    p.add_argument("state", nargs="?", default="state", choices=("on", "off", "state"))

    p = verb("add-flag", cmd_add_flag, "add a halogen flag KEY[=VALUE]")
    p.add_argument("name"); p.add_argument("key"); p.add_argument("value", nargs="?")
    p = verb("set-flag", cmd_set_flag, "change an active flag")
    p.add_argument("name"); p.add_argument("key"); p.add_argument("value")
    p = verb("rm-flag", cmd_rm_flag, "remove an active flag")
    p.add_argument("name"); p.add_argument("key")

    p = verb("add-option", cmd_add_option, "append a raw podman option")
    p.add_argument("name"); p.add_argument("key"); p.add_argument("value", nargs="?")
    p = verb("set-option", cmd_set_option,
             "replace one option's VALUE (IDENT: index or unique key)")
    p.add_argument("name"); p.add_argument("ident")
    p.add_argument("value", nargs="?")
    p = verb("rm-option", cmd_rm_option, "remove one option (IDENT: index or unique key)")
    p.add_argument("name"); p.add_argument("ident")

    p = verb("set-run", cmd_set_run, "set a typed run setting")
    p.add_argument("name"); p.add_argument("key"); p.add_argument("value")
    p = verb("rm-run", cmd_rm_run, "unset a run setting (default applies again)")
    p.add_argument("name"); p.add_argument("key")

    verb("write", cmd_write, "export runners/<name>_runner.py").add_argument("name")
    p = verb("init", cmd_init, "bootstrap workspace config + first profile")
    p.add_argument("--name", help="name for the first profile (default: config default_profile)")
    p = verb("edit", cmd_edit, "interactive whiptail editor")
    p.add_argument("name", nargs="?")
    return parser


# Verbs whose trailing args are ALL positional and may legitimately begin
# with '-' (podman options and negative numbers are data here: `hprofile
# rm-option p --cpus`). argparse would read such tokens as flags, so the
# POSIX `--` separator is spliced in after the verb name.
BARE_ARG_VERBS = {"add-flag", "set-flag", "rm-flag", "add-option",
                  "set-option", "rm-option", "set-run", "rm-run"}


def _splice_ddash(argv: list) -> list:
    i = 0
    if argv[:1] == ["--workspace"]:
        i = 2                       # --workspace DIR
    elif argv[:1] and str(argv[0]).startswith("--workspace="):
        i = 1                       # --workspace=DIR (same form argparse takes)
    if i < len(argv) and argv[i] in BARE_ARG_VERBS:
        return argv[:i + 1] + ["--"] + argv[i + 1:]
    return argv


def main(argv=None) -> int:
    argv = _splice_ddash(list(sys.argv[1:] if argv is None else argv))
    args = build_parser().parse_args(argv)
    ws_root = ws_mod.Workspace(ws_mod.resolve(args.workspace))
    return args.fn(ws_root, args)
