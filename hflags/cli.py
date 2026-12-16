"""hflags CLI: argparse verbs, one-line results, exit 0 ok / 1 error /
2 usage / 130 picker-cancelled."""
from __future__ import annotations

import argparse
import difflib
import json
import sys

from hcfg import workspace as ws

from . import browse, catalog, config as config_mod, fetch


def _load_catalog(ws_root):
    """Read + print-on-error helper shared by the reading verbs."""
    try:
        return catalog.read(ws_root.flags_catalog)
    except catalog.CatalogError as exc:
        print(f"error: {exc}")
        return None


def cmd_update(ws_root, args) -> int:
    try:
        cfg = config_mod.load(ws_root)
    except ValueError as exc:
        print(f"update: {exc}")
        return 1
    for warn in cfg["_warnings"]:
        print(f"update: warn: {warn}")
    rc, msg = fetch.update(ws_root, cfg, source_url=args.url, from_file=args.from_file)
    print(msg)
    return rc


def cmd_list(ws_root, args) -> int:
    doc = _load_catalog(ws_root)
    if doc is None:
        return 1
    flags = doc["flags"]
    if args.section:
        needle = args.section.lower()
        flags = [f for f in flags if needle in f.get("section", "").lower()]
    if args.json:
        print(json.dumps(flags, indent=2))
    else:
        for f in flags:
            print(f["flag"])
    return 0


def cmd_search(ws_root, args) -> int:
    doc = _load_catalog(ws_root)
    if doc is None:
        return 1
    needle = args.text.lower()
    hits = [f for f in doc["flags"]
            if any(needle in str(f.get(k, "")).lower()
                   for k in ("flag", "description", "section"))]
    if not hits:
        print(f"search: no flag matches {args.text!r}")
        return 1
    if args.json:
        print(json.dumps(hits, indent=2))
    else:
        for f in hits:
            print(f"{f['flag']}\t{f['default']}\t{f['section']}")
    return 0


def cmd_show(ws_root, args) -> int:
    doc = _load_catalog(ws_root)
    if doc is None:
        return 1
    entry = catalog.by_name(doc).get(args.flag.upper())
    if entry is None:
        near = difflib.get_close_matches(args.flag.upper(),
                                         catalog.by_name(doc), n=5)
        hint = f" - closest: {', '.join(near)}" if near else ""
        print(f"show: no flag {args.flag!r}{hint}")
        return 1
    print(json.dumps(entry, indent=2))
    return 0


def cmd_default(ws_root, args) -> int:
    doc = _load_catalog(ws_root)
    if doc is None:
        return 1
    entry = catalog.by_name(doc).get(args.flag.upper())
    if entry is None:
        print(f"default: no flag {args.flag!r}")
        return 1
    print(entry["default"])
    return 0


def cmd_sections(ws_root, args) -> int:
    doc = _load_catalog(ws_root)
    if doc is None:
        return 1
    counts: dict[str, int] = {}
    for f in doc["flags"]:
        counts[f.get("section", "")] = counts.get(f.get("section", ""), 0) + 1
    for section in sorted(counts):
        print(f"{section}\t{counts[section]}")
    return 0


def cmd_info(ws_root, args) -> int:
    doc = _load_catalog(ws_root)
    if doc is None:
        return 1
    print(f"catalog: {ws_root.flags_catalog}")
    print(f"source: {doc.get('source')}")
    print(f"fetched_at: {doc.get('fetched_at')}")
    print(f"flags: {len(doc['flags'])}")
    return 0


def cmd_pick(ws_root, args) -> int:
    doc = _load_catalog(ws_root)
    if doc is None:
        return 1
    try:
        cfg = config_mod.load(ws_root)
    except ValueError:
        cfg = dict(config_mod.FIELDS)
    rc, payload = browse.pick(doc["flags"], cfg, as_json=args.json)
    if payload:
        print(payload)
    if rc == 130:
        print("pick: cancelled", file=sys.stderr)
    return rc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hflags",
        description="halogen flag browser: fetch and browse the flag catalog "
                    "that hprofile's picker reads (workspace/flags.json).")
    parser.add_argument("--workspace", metavar="DIR",
                        help="workspace root (default: $HCFG_WORKSPACE or "
                             "the sibling workspace/ folder)")
    sub = parser.add_subparsers(dest="verb", required=True)

    p = sub.add_parser("update", help="fetch FLAGS.md into the workspace catalog")
    p.add_argument("--from", dest="from_file", metavar="FILE",
                   help="parse a local FLAGS.md instead of fetching")
    p.add_argument("--url", help="override the flags URL for this run")
    p.set_defaults(fn=cmd_update)

    p = sub.add_parser("list", help="flag names (optionally filtered by section)")
    p.add_argument("--section", metavar="TEXT", help="case-insensitive section substring")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_list)

    p = sub.add_parser("search", help="substring search over flag, description, section")
    p.add_argument("text")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_search)

    p = sub.add_parser("show", help="one flag as JSON (default, section, description)")
    p.add_argument("flag")
    p.set_defaults(fn=cmd_show)

    p = sub.add_parser("default", help="just a flag's documented default cell")
    p.add_argument("flag")
    p.set_defaults(fn=cmd_default)

    sub.add_parser("sections", help="section -> flag count").set_defaults(fn=cmd_sections)
    sub.add_parser("info", help="catalog source, timestamp, count").set_defaults(fn=cmd_info)

    p = sub.add_parser("pick", help="interactively pick one flag (fzf, else numbered list)")
    p.add_argument("--json", action="store_true",
                   help="print the chosen entry as JSON (machine contract for hprofile)")
    p.set_defaults(fn=cmd_pick)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    ws_root = ws.Workspace(ws.resolve(args.workspace))
    return args.fn(ws_root, args)
