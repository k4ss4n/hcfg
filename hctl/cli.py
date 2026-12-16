"""hctl CLI: lifecycle verbs (status/start/stop/swap/journal).

Machine contract shared with the MCP bridge: one result line per verb,
exit 0 ok / 1 operational error / 2 usage. hctl never edits profiles or
runners - it orchestrates what hprofile exported.
"""
from __future__ import annotations

import argparse

from hcfg import workspace as ws_mod

from . import config as config_mod, lifecycle


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hctl",
        description="halogen runner lifecycle. "
                    "Runners live in the workspace and are controlled through "
                    "their control sockets; profiles/runners are produced by "
                    "hprofile.")
    parser.add_argument("--workspace", metavar="DIR",
                        help="workspace root (default: $HCFG_WORKSPACE or "
                             "the sibling workspace/ folder)")
    sub = parser.add_subparsers(dest="verb", required=True)

    def verb(name, fn, help_text=""):
        p = sub.add_parser(name, help=help_text, description=help_text or name)
        p.set_defaults(fn=fn)
        return p

    p = verb("status", lifecycle.status_verb,
             "live runner state via control sockets")
    p.add_argument("profile", nargs="?")

    p = verb("start", lifecycle.start_verb,
             "start a runner: preflight, spawn detached, gate on ready")
    p.add_argument("name")
    p.add_argument("--timeout", type=int, metavar="SECONDS",
                   help="ready-gate seconds (default: profile run.ready_timeout; "
                        "a true cold start waits unbounded unless the profile "
                        "sets cold_start_no_timeout=false)")

    p = verb("stop", lifecycle.stop_verb, "gracefully stop a live runner")
    p.add_argument("name")

    p = verb("swap", lifecycle.swap_verb,
             "hot swap: preflight target, stop current, start target, "
             "roll back to the fallback on failure")
    p.add_argument("target")
    p.add_argument("fallback", nargs="?",
                   help="rollback profile (default: the runner serving the port)")
    p.add_argument("--timeout", type=int, metavar="SECONDS",
                   help="ready-gate seconds (default: profile run.ready_timeout)")

    p = verb("journal", lifecycle.journal_verb,
             "tail the lifecycle journal (or one runner's log)")
    p.add_argument("profile", nargs="?",
                   help="tail runners/<profile>.log instead of lifecycle.log")
    p.add_argument("-n", type=int, default=20, metavar="LINES")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    ws = ws_mod.Workspace(ws_mod.resolve(args.workspace))
    cfg, warnings = config_mod.load(ws)
    for warn in warnings:
        print(f"warn: {warn}")
    kwargs = vars(args)
    kwargs.pop("verb", None)
    kwargs.pop("workspace", None)
    if "profile" in kwargs:  # status/journal take --profile on CLI...
        kwargs["name"] = kwargs.pop("profile")  # ...verbs speak `name`
    kwargs["_cfg"] = cfg
    return args.fn(ws, **kwargs)
