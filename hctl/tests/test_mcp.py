"""The MCP surface over real stdio: protocol plumbing, the native lifecycle
tools, and the bridged profile tools (which prove the hprofile CLI contract
end to end - the bridge is a subprocess call, never an import)."""
import json
import os
import subprocess
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1]
BIN = TOOL / "bin" / "hctl-mcp"


def rpc(ws, calls, env_extra=None, timeout=180):
    """Feed initialize + notifications + calls over stdin, collect replies
    by id. One process per test keeps state hermetic."""
    msgs = [{"jsonrpc": "2.0", "id": 0, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"}]
    msgs += calls
    env = dict(os.environ)
    env["HCFG_WORKSPACE"] = str(ws)
    env["PATH"] = f"{TOOL / 'tests' / 'fakebin'}{os.pathsep}{env['PATH']}"
    env.pop("WAYLAND_DISPLAY", None)
    env.pop("DISPLAY", None)
    env.update(env_extra or {})
    stdin = "".join(json.dumps(m) + "\n" for m in msgs)
    proc = subprocess.run([sys.executable, str(BIN)], input=stdin,
                          capture_output=True, text=True, env=env, timeout=timeout)
    assert proc.returncode == 0, proc.stderr
    replies = {}
    for line in proc.stdout.splitlines():
        if line.strip():
            doc = json.loads(line)
            replies[doc.get("id")] = doc
    return replies


def call(id_, name, arguments=None):
    return {"jsonrpc": "2.0", "id": id_, "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}}}


def text_of(reply):
    return reply["result"]["content"][0]["text"]


def test_protocol_plumbing():
    replies = rpc(Path("/unused"), [
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 2, "method": "bogus/method"},
        call(3, "no_such_tool"),
        call(4, "runner_start", {}),  # missing required arg
        {"jsonrpc": "2.0", "id": 5, "method": "ping"},
    ])
    init = replies[0]["result"]
    assert init["protocolVersion"] == "2025-06-18"
    assert init["serverInfo"]["name"] == "hctl"
    names = {t["name"] for t in replies[1]["result"]["tools"]}
    assert {"runner_status", "runner_start", "runner_stop", "runner_swap",
            "journal_tail", "list_profiles", "create_profile", "set_run",
            "write_runner", "delete_profile", "protect_profile"} <= names
    for tool in replies[1]["result"]["tools"]:
        assert tool["annotations"]["title"] and "inputSchema" in tool
    assert replies[2]["error"]["code"] == -32601
    assert replies[3]["error"]["code"] == -32602
    assert replies[4]["error"]["code"] == -32602  # bad arguments
    assert replies[5]["result"] == {}
    assert None not in replies  # the notification got no reply line


def test_bridge_profile_tools_use_hprofile_contract(ws, make):
    """Bridged calls mutate the workspace through hprofile's CLI contract -
    same one-liners + exit codes the tests pin in hprofile."""
    replies = rpc(ws, [
        call(1, "create_profile", {"name": "m1"}),
        call(2, "list_profiles"),
        call(3, "add_flag", {"profile": "m1", "key": "HALOGEN_X", "value": "1"}),
        call(4, "show_profile", {"profile": "m1"}),
        call(5, "set_run", {"profile": "m1", "key": "viewer", "value": "false"}),
        call(6, "set_run", {"profile": "m1", "key": "ready_timeout", "value": "7"}),
        call(7, "set_run", {"profile": "m1", "key": "ready_timeout", "value": "1"}),
        call(8, "delete_profile", {"profile": "m1"}),
    ])
    assert not replies[1]["result"]["isError"] and "create:" in text_of(replies[1])
    assert "m1" in text_of(replies[2])
    assert "add-flag:" in text_of(replies[3])
    prof = json.loads(text_of(replies[4])[:text_of(replies[4]).index("\nrun effective:")]
                      if "run effective:" in text_of(replies[4])
                      else text_of(replies[4]))
    assert prof["flags"]["HALOGEN_X"] == "1"
    assert "viewer = false" in text_of(replies[5])       # op one-liner
    assert "ready_timeout = 7" in text_of(replies[6])
    assert replies[7]["result"]["isError"]  # range 5-3600 enforced by hprofile
    assert not replies[8]["result"]["isError"]
    j = (ws / "runners" / "lifecycle.log").read_text()
    assert "MCP tools/call create_profile" in j
    assert "MCP result delete_profile" in j


def test_native_lifecycle_tools(ws, make):
    make("srv", run={"viewer": False})
    replies = rpc(ws, [
        call(1, "runner_status", {"profile": "srv"}),
        call(2, "runner_start", {"profile": "srv"}),
        call(3, "runner_status", {"profile": "srv"}),
        call(4, "runner_stop", {"profile": "srv"}),
        call(5, "journal_tail", {"n": 50}),
    ])
    assert replies[1]["result"]["isError"]        # not running yet
    assert not replies[2]["result"]["isError"] and "ready" in text_of(replies[2])
    snap = json.loads(text_of(replies[3]).removeprefix("status: "))
    assert snap["state"] == "ready" and snap["profile"] == "srv"
    assert not replies[4]["result"]["isError"]
    assert "spawn 'srv'" in text_of(replies[5])


def test_swap_tool_via_mcp(ws, make):
    port = make("cur", run={"viewer": False})
    make("nxt", port=port, run={"viewer": False})
    rpc(ws, [call(1, "runner_start", {"profile": "cur"})])
    replies = rpc(ws, [
        call(2, "runner_swap", {"target": "nxt"}),
        call(3, "runner_status", {}),
    ])
    assert not replies[2]["result"]["isError"] and "now serving 'nxt'" in text_of(replies[2])
    assert '"nxt"' in text_of(replies[3])


def test_journal_mcp_can_be_disabled(ws, tmp_path):
    cfg = tmp_path / "hctl.json"
    cfg.write_text(json.dumps({"probe_desktop": False, "journal_mcp": False}))
    rpc(ws, [call(1, "runner_status", {})], env_extra={"HCTL_CONFIG": str(cfg)})
    log = ws / "runners" / "lifecycle.log"
    assert "MCP tools/call" not in (log.read_text() if log.is_file() else "")


def test_bridge_argv_is_whitelisted_and_set_option_matches_cli(ws, make):
    """Review pins: (a) a client that ignores the declared inputSchema must
    not smuggle extra argv tokens into the hprofile subprocess; (b) the
    set_option bridge must match the CLI grammar (value-only edit) - it
    once shipped sending an arity the CLI rejects; (c) a traversal name
    reaching protect cannot write outside the workspace."""
    replies = rpc(ws, [
        call(1, "create_profile", {"name": "sh"}),
        call(2, "add_option", {"profile": "sh", "key": "--cpus", "value": "2"}),
        call(3, "set_option", {"profile": "sh", "ident": "--cpus", "value": "4"}),
        call(4, "show_profile", {"profile": "sh", "surprise": "--help"}),
        call(5, "protect_profile", {"profile": "../../outside", "state": "on"}),
    ])
    assert not replies[3]["result"]["isError"], text_of(replies[3])
    assert "(--cpus) = 4" in text_of(replies[3])
    assert "usage:" not in text_of(replies[4])       # injected flag never reached argv
    assert replies[5]["result"]["isError"]          # sanitized name: profile not found
    assert not (ws.parent / "outside.json").exists()
    prof = text_of(replies[4])
    assert '"value": "4"' in prof                   # value landed, key survived


def test_mcp_argument_hygiene(ws):
    """Bridge pins: a non-integer timeout is
    refused BEFORE any spawn; name-like arguments that start with '-' are
    refused (the bridged CLI would act on them as options and the bridge
    would report its usage dump as success); a null flag value means
    valueless, not the string \"None\"."""
    replies = rpc(ws, [
        call(1, "create_profile", {"name": "hyg"}),
        call(2, "runner_start", {"profile": "hyg", "timeout": "boom"}),
        call(3, "show_profile", {"profile": "--help"}),
        call(4, "protect_profile", {"profile": "hyg", "state": "--help"}),
        call(5, "create_profile", {"name": "--sneaky"}),
        call(6, "add_flag", {"profile": "hyg", "key": "HALOGEN_N", "value": None}),
        call(7, "show_profile", {"profile": "hyg"}),
        call(8, "runner_status", {}),
    ])
    assert replies[1]["result"]["isError"] is False
    assert replies[2]["result"]["isError"] and "integer" in text_of(replies[2])
    assert replies[3]["result"]["isError"]
    assert replies[4]["result"]["isError"] and "on/off/state" in text_of(replies[4])
    assert replies[5]["result"]["isError"]
    assert replies[6]["result"]["isError"] is False
    body = text_of(replies[7])
    prof = json.loads(body[:body.index("\nrun effective:")]
                      if "run effective:" in body else body)
    assert prof["flags"]["HALOGEN_N"] == ""
    # the refused start never spawned anything
    assert "no live runners" in text_of(replies[8])


def test_mcp_swap_timeout_validated_before_spawn(ws):
    """Raw JSON reaching runner_swap must be coerced before anything spawns
    (argparse shields the CLI from 'abc' but not from -5; MCP has neither)."""
    replies = rpc(ws, [
        call(1, "runner_swap", {"target": "nope", "fallback": "nope2",
                                "timeout": "boom"}),
        call(2, "runner_swap", {"target": "nope", "fallback": "nope2",
                                "timeout": 0}),
    ])
    assert replies[1]["result"]["isError"] and "timeout" in text_of(replies[1])
    assert replies[2]["result"]["isError"] and "timeout" in text_of(replies[2])
