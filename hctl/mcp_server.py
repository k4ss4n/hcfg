"""hctl-mcp: newline-delimited JSON-RPC 2.0 over stdio (MCP server).

Thin adapter, two kinds of tools:
- native lifecycle tools (runner_status/start/stop/swap, journal_tail) call
  the exact functions the hctl CLI verbs call;
- profile tools BRIDGE to hprofile's headless CLI as a subprocess, honouring
  its documented contract (one result line, exit 0/1). No imports from the
  other tools - the contracts are the interface, so each tool stays
  standalone and the bridge even works against a differently-installed
  hprofile (env HPROFILE_BIN).

No policy, no state of its own - permissions and gating are the harness's
job; this server only speaks the protocol and never refuses an operation on
judgment. Every tools/call is journaled (pid+ppid) unless config says off.

Register in your MCP host as, e.g.:
    command: "python3", args: ["/path/to/hcfg/hctl/bin/hctl-mcp"]
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from hcfg import workspace as ws_mod

from . import config as config_mod, journal, lifecycle

PROTOCOL_LATEST = "2025-06-18"
PROTOCOL_SUPPORTED = {"2025-06-18", "2024-11-05"}
SERVER_INFO = {"name": "hctl", "version": "0.1"}
BRIDGE_TIMEOUT = 300


# --- hprofile bridge ---------------------------------------------------------

def resolve_hprofile_bin() -> str | None:
    """env HPROFILE_BIN -> sibling ../hprofile/bin/hprofile -> PATH."""
    env = os.environ.get("HPROFILE_BIN")
    if env:
        return env
    sibling = Path(__file__).resolve().parents[1] / "hprofile" / "bin" / "hprofile"
    if sibling.is_file():
        return str(sibling)
    return shutil.which("hprofile")


def _bridge(verb: str, args: list[str]) -> tuple[int, str]:
    """One hprofile CLI call; returns (rc, stdout text). Contract: hprofile
    prints one result line per mutation verb and exits 0/1."""
    binary = resolve_hprofile_bin()
    if not binary:
        return 1, ("error: hprofile not found - install hprofile next to "
                   "hctl or set HPROFILE_BIN")
    cmd = [sys.executable, binary, verb, *[str(x) for x in args]]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=BRIDGE_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, f"error: hprofile bridge failed: {exc}"
    text = (proc.stdout + proc.stderr).strip()
    return proc.returncode, text or f"{verb}: rc {proc.returncode}"


def _say(verb: str, args: list[str]) -> int:
    """Bridge whose result text goes to stdout like the native verbs print,
    so _call captures both tool families the same way."""
    rc, text = _bridge(verb, args)
    print(text)
    return rc


# --- tool table ---------------------------------------------------------------

def _obj(props=None, required=None):
    schema = {"type": "object", "properties": props or {}}
    if required:
        schema["required"] = required
    return schema


_S = {"type": "string"}
_P = {
    "profile": _S, "name": _S, "source": {"type": "string",
        "description": "copy an existing profile instead of blank"},
    "new": _S, "key": _S, "value": _S,
    "ident": {"type": "string", "description": "option list index or unique key"},
    "target": _S, "fallback": _S,
    "state": {"enum": ["on", "off", "state"]},
    "n": {"type": "integer", "minimum": 1, "maximum": 2000},
    "timeout": {"type": "integer", "minimum": 1,
                "description": "seconds to wait for ready (default: profile run "
                               "ready_timeout; a true cold start waits unbounded)"},
}

# name -> (description, inputSchema, annotations, runner(ws, cfg, kwargs) -> rc)
# The runner prints; _call captures stdout, exactly like the CLI contract.


def _read(desc):
    return {"title": desc, "readOnlyHint": True, "destructiveHint": False,
            "idempotentHint": True, "openWorldHint": False}


def _write(desc, destructive=False):
    return {"title": desc, "readOnlyHint": False,
            "destructiveHint": destructive, "idempotentHint": False,
            "openWorldHint": False}


def _profile_tool(verb, *extra_keys):
    """Factory for the straight bridges. Only the DECLARED keys forward,
    in this fixed order: a client that ignores the declared inputSchema
    cannot inject extra argv tokens into the hprofile subprocess."""
    def run(ws, cfg, a):
        err = _ident_ok(a.get("profile"))
        if err:
            print(err)
            return 1
        args = [a["profile"]] + [a[k] for k in extra_keys if a.get(k) is not None]
        return _say(verb, args)
    return run


def _ident_ok(*vals):
    """'' or an error phrase. A NAME-LIKE argument (profile, new name,
    source) starting with '-' would be hijacked as an option by the
    bridged CLI - argparse acts on --help before any handler runs, and the
    bridge would report the usage dump as success. Option keys/values are
    NOT identity-like: those verbs splice `--` internally."""
    for v in vals:
        if isinstance(v, str) and v.startswith("-"):
            return f"error: name-like argument must not start with '-': {v!r}"
    return ""


def _say_safe(verb, args, *identity):
    err = _ident_ok(*identity)
    if err:
        print(err)
        return 1
    return _say(verb, args)


def _protect_tool(ws, a):
    if a.get("state") not in ("on", "off", "state"):
        print(f"error: state must be one of on/off/state, got {a.get('state')!r}")
        return 1
    return _say_safe("protect", [a["profile"], a["state"]], a["profile"])


TOOLS = {
    # --- bridged profile tools (contract: hprofile CLI) ---
    "list_profiles": ("Names of all runner profiles.", _obj(), _read("List profiles"),
                      lambda ws, cfg, a: _say("list", [])),
    "show_profile": ("Full profile as JSON (plus effective run settings).",
                     _obj({"profile": _P["profile"]}, ["profile"]), _read("Show profile"),
                     _profile_tool("show")),
    "show_command": ("The podman command a profile builds.",
                     _obj({"profile": _P["profile"]}, ["profile"]), _read("Show command"),
                     _profile_tool("show-command")),
    "create_profile": ("Create a blank profile (five required fields), or copy "
                       "an existing one via source.",
                       _obj({"name": _P["name"], "source": _P["source"]}, ["name"]),
                       _write("Create profile"),
                       lambda ws, cfg, a: _say_safe(
                           "create",
                           [a["name"]] + (["--from", a["source"]] if a.get("source") else []),
                           a["name"], a.get("source"))),
    "copy_profile": ("Copy a profile to a new name (never overwrites).",
                     _obj({"profile": _P["profile"], "new": _P["new"]}, ["profile", "new"]),
                     _write("Copy profile"),
                     lambda ws, cfg, a: _say_safe("copy", [a["profile"], a["new"]],
                                                a["profile"], a["new"])),
    "rename_profile": ("Rename a profile (never overwrites).",
                       _obj({"profile": _P["profile"], "new": _P["new"]}, ["profile", "new"]),
                       _write("Rename profile"),
                       lambda ws, cfg, a: _say_safe("rename", [a["profile"], a["new"]],
                                                a["profile"], a["new"])),
    "delete_profile": ("Delete a profile (irreversible).",
                       _obj({"profile": _P["profile"]}, ["profile"]),
                       _write("Delete profile", destructive=True),
                       lambda ws, cfg, a: _say_safe("delete", [a["profile"], "--yes"],
                                                a["profile"])),
    "protect_profile": ("Read-only guard on/off/state; protected profiles refuse "
                        "mutation but can be copied.",
                        _obj({"profile": _P["profile"], "state": _P["state"]},
                             ["profile", "state"]),
                        _write("Protect profile"),
                        lambda ws, cfg, a: _protect_tool(ws, a)),
    "add_flag": ("Add a halogen flag KEY[=VALUE].",
                 _obj({"profile": _P["profile"], "key": _P["key"], "value": _P["value"]},
                      ["profile", "key"]), _write("Add flag"),
                 lambda ws, cfg, a: _say(
                     "add-flag", [a["profile"], a["key"]]
                     + ([a["value"]] if a.get("value") is not None else []))),
    "set_flag": ("Change an active flag's value.",
                 _obj({"profile": _P["profile"], "key": _P["key"], "value": _P["value"]},
                      ["profile", "key", "value"]), _write("Set flag"),
                 lambda ws, cfg, a: _say("set-flag", [a["profile"], a["key"], a["value"]])),
    "rm_flag": ("Remove an active flag.",
                _obj({"profile": _P["profile"], "key": _P["key"]}, ["profile", "key"]),
                _write("Remove flag"),
                lambda ws, cfg, a: _say("rm-flag", [a["profile"], a["key"]])),
    "add_option": ("Append a raw podman option (free-form; keys starting with "
                   "- are fine).",
                   _obj({"profile": _P["profile"], "key": _P["key"], "value": _P["value"]},
                        ["profile", "key"]), _write("Add option"),
                   lambda ws, cfg, a: _say(
                       "add-option", [a["profile"], a["key"]]
                       + ([a["value"]] if a.get("value") is not None else []))),
    "set_option": ("Replace one option's VALUE (IDENT: index or unique "
                   "key); the option keeps its key.",
                   _obj({"profile": _P["profile"], "ident": _P["ident"],
                         "value": _P["value"]},
                        ["profile", "ident"]), _write("Set option value"),
                   lambda ws, cfg, a: _say(
                       "set-option", [a["profile"], a["ident"]]
                       + ([a["value"]] if a.get("value") is not None else []))),
    "rm_option": ("Remove one option entry (IDENT: index or unique key).",
                  _obj({"profile": _P["profile"], "ident": _P["ident"]},
                       ["profile", "ident"]), _write("Remove option"),
                  lambda ws, cfg, a: _say("rm-option", [a["profile"], a["ident"]])),
    "set_run": ("Set a typed run setting (viewer bool, viewer_close bool, "
                "ready_timeout int 5-3600, cold_start_no_timeout bool). VALUE "
                "is text and gets coerced and validated.",
                _obj({"profile": _P["profile"], "key": _P["key"], "value": _P["value"]},
                     ["profile", "key", "value"]), _write("Set run setting"),
                lambda ws, cfg, a: _say("set-run", [a["profile"], a["key"], str(a["value"])])),
    "rm_run": ("Unset a run setting (the default applies again).",
               _obj({"profile": _P["profile"], "key": _P["key"]}, ["profile", "key"]),
               _write("Unset run setting"),
               lambda ws, cfg, a: _say("rm-run", [a["profile"], a["key"]])),
    "write_runner": ("Generate runners/<profile>_runner.py from the saved profile.",
                     _obj({"profile": _P["profile"]}, ["profile"]), _write("Write runner"),
                     lambda ws, cfg, a: _say_safe("write", [a["profile"]], a["profile"])),

    # --- native lifecycle tools (control sockets) ---
    "runner_status": ("Live runner state via control sockets; empty profile = "
                      "all live runners.",
                      _obj({"profile": _P["profile"]}), _read("Runner status"),
                      lambda ws, cfg, a: lifecycle.status_verb(ws, a.get("profile"))),
    "runner_start": ("Start a runner: preflight, spawn detached, gate on ready.",
                     _obj({"profile": _P["profile"], "timeout": _P["timeout"]}, ["profile"]),
                     _write("Start runner"),
                     lambda ws, cfg, a: lifecycle.start_verb(
                         ws, a["profile"], timeout=a.get("timeout"), _cfg=cfg)),
    "runner_stop": ("Gracefully stop a live runner (control socket).",
                    _obj({"profile": _P["profile"]}, ["profile"]),
                    _write("Stop runner", destructive=True),
                    lambda ws, cfg, a: lifecycle.stop_verb(ws, a["profile"])
                    ),
    "runner_swap": ("Hot-swap runners: preflight target; stop the runner serving its "
                    "port; start target; on failure restore fallback (default: the "
                    "runner that was serving). Refuses without an active runner unless "
                    "fallback is given. A target that fails its ready gate but stays "
                    "alive is stopped before the fallback starts.",
                    _obj({"target": _P["target"], "fallback": _P["fallback"],
                          "timeout": _P["timeout"]}, ["target"]),
                    _write("Swap runners", destructive=True),
                    lambda ws, cfg, a: lifecycle.swap_verb(
                        ws, a["target"], fallback=a.get("fallback"),
                        timeout=a.get("timeout"), _cfg=cfg)
                    ),
    "journal_tail": ("Tail the lifecycle journal (or one runner's log).",
                     _obj({"profile": _P["profile"], "n": _P["n"]}), _read("Journal tail"),
                     lambda ws, cfg, a: lifecycle.journal_verb(
                         ws, a.get("profile"), n=a.get("n") or 20)),
}


def _call(ws, cfg, name: str, arguments: dict) -> tuple[str, bool]:
    """Run one tool; return (text, is_error). Native runners print and return
    rc; bridge runners return (rc, text) directly."""
    if cfg.get("journal_mcp", True):
        journal.write(ws, f"MCP tools/call {name} args={json.dumps(arguments or {})}")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = TOOLS[name][3](ws, cfg, arguments)
    text = buf.getvalue().strip() or f"{name}: rc {rc}"
    if cfg.get("journal_mcp", True):
        journal.write(ws, f"MCP result {name}: rc={rc} {text[:160]}")
    return text, rc != 0


# --- protocol ------------------------------------------------------------------

def _handle(ws, cfg, msg: dict):
    """One JSON-RPC message -> reply dict, or None for notifications."""
    method = msg.get("method", "")
    mid = msg.get("id")
    if mid is None:  # notification (initialized, cancelled, ...): no reply
        return None
    if method == "initialize":
        wanted = (msg.get("params") or {}).get("protocolVersion", "")
        version = wanted if wanted in PROTOCOL_SUPPORTED else PROTOCOL_LATEST
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": version,
            "capabilities": {"tools": {}},
            "serverInfo": SERVER_INFO}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        tools = [{"name": n, "description": d, "inputSchema": s, "annotations": ann}
                 for n, (d, s, ann, _f) in TOOLS.items()]
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": tools}}
    if method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name")
        if name not in TOOLS:
            return {"jsonrpc": "2.0", "id": mid,
                    "error": {"code": -32602, "message": f"unknown tool {name!r}"}}
        try:
            text, is_error = _call(ws, cfg, name, params.get("arguments") or {})
        except (KeyError, TypeError) as exc:
            return {"jsonrpc": "2.0", "id": mid,
                    "error": {"code": -32602, "message": f"bad arguments: {exc}"}}
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "content": [{"type": "text", "text": text}], "isError": is_error}}
    return {"jsonrpc": "2.0", "id": mid,
            "error": {"code": -32601, "message": f"unknown method {method!r}"}}


def main(argv=None) -> int:
    import argparse
    parser = argparse.ArgumentParser(prog="hctl-mcp",
                                     description="MCP server over stdio")
    parser.add_argument("--workspace", metavar="DIR")
    args = parser.parse_args(argv)
    ws = ws_mod.Workspace(ws_mod.resolve(args.workspace))
    cfg, _warn = config_mod.load(ws)
    journal.write(ws, f"MCP server up argv={argv or []}")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None,
                     "error": {"code": -32700, "message": "parse error"}}
        else:
            try:
                reply = _handle(ws, cfg, msg)
            except Exception as exc:  # never die on a bad request
                reply = {"jsonrpc": "2.0", "id": msg.get("id"),
                         "error": {"code": -32603, "message": f"internal error: {exc}"}}
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()
    return 0
