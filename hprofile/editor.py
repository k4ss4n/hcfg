"""`edit` verb: whiptail menu loop over a live buffer of one profile.

Same operations as the headless CLI (load -> op -> save), presented as
menus. Whiptail dialogs have no cancel button: ESC or a back item aborts
the current flow back to the main menu. The dirty gate guards the exporter:
`write runner` requires a saved buffer, so a runner always corresponds to
an on-disk profile (ADR-7: runners are cheap artifacts; drift is tolerated,
the gate is what prevents the destructive accident).
"""
from __future__ import annotations

import copy

from hcfg import settings

from . import config as config_mod, model, picker, runner_gen, tui


def _entry_label(entry):
    label = entry["key"]
    if entry.get("value"):
        label += " " + entry["value"]
    return label


def edit_session(workspace, name, cfg) -> int:
    loaded, err = model.load_checked(workspace, name)
    if loaded is None:
        print(f"edit: {err}")
        return 1
    buf: dict = copy.deepcopy(loaded)
    dirty = False

    while True:
        title = f"hprofile edit - profile: {buf['name']}"
        if dirty:
            title += " [modified]"
        items = [
            ("add-flag", "add flag (from flag catalog via hflags)"),
            ("edit-flag", "edit flag (active flags)"),
            ("remove-flag", "remove flag (active flags)"),
            ("add-option", "add option (podman container settings)"),
            ("edit-option", "edit option"),
            ("remove-option", "remove option"),
            ("run-settings", "run settings (viewer, ready timeout...)"),
            ("show-command", "show full command this config writes"),
            ("save", "save profile"),
            ("save-as", "copy profile to new name"),
            ("rename", "rename profile"),
            ("load", "load another profile"),
            ("write", "write runner"),
            ("protect", ("unprotect (allow edits again)" if buf.get("protected")
                         else "protect (mark read-only)")),
            ("exit", "exit (discard unsaved)"),
        ]
        try:
            choice = tui.menu(title, items)
        except RuntimeError as exc:
            print(f"edit: {exc}")
            return 1
        if choice is None:  # ESC at top level
            continue

        try:  # any dialog death mid-flow returns to the main menu
            if choice == "add-flag":
                entry = picker.pick_flag(workspace)
                if entry is None:
                    continue
                value = tui.inputbox(
                    f"flag value - {entry['flag']}",
                    f"value for {entry['flag']} (default: {entry.get('default', '')}, "
                    "empty allowed)",
                    picker.clean_default(entry.get("default", "")))
                if value is None:
                    continue
                ok, msg = model.op_add_flag(buf, entry["flag"], value)
                if not ok:
                    tui.msgbox("add flag", msg)
                    continue
                dirty = True

            elif choice == "edit-flag":
                if not buf["flags"]:
                    tui.msgbox("edit flag", "no active flags")
                    continue
                sel = tui.menu("edit flag",
                               [("back", "(back to menu)")]
                               + [(k, str(v)[:48]) for k, v in buf["flags"].items()],
                               "select an active flag")
                if sel is None or sel not in buf["flags"]:
                    continue
                value = tui.inputbox(f"flag value - {sel}",
                                     f"new value for {sel} (empty allowed)",
                                     str(buf["flags"][sel]))
                if value is None:
                    continue
                if model.op_set_flag(buf, sel, value)[0]:
                    dirty = True

            elif choice == "remove-flag":
                if not buf["flags"]:
                    tui.msgbox("remove flag", "no active flags")
                    continue
                sel = tui.menu("remove flag",
                               [("back", "(back to menu)")]
                               + [(k, str(v)[:48]) for k, v in buf["flags"].items()],
                               "select a flag to remove")
                if sel is None or sel not in buf["flags"]:
                    continue
                if model.op_remove_flag(buf, sel)[0]:
                    dirty = True

            elif choice == "add-option":
                active = {(e["key"], e.get("value", "")) for e in buf["options"]}
                presets = []
                for i, entry in enumerate(cfg["curated_options"]):
                    key = entry[0]
                    value = entry[1] if len(entry) > 1 else ""
                    if (key, value) in active or key in model.SPECIAL_KEYS:
                        continue
                    presets.append((f"p{i}", _entry_label({"key": key, "value": value})))
                sel = tui.menu("add option",
                               [("back", "(back to menu)")] + presets
                               + [("custom", "custom option (free form)")],
                               "select a curated option or custom")
                if sel is None or sel == "back":
                    continue
                if sel == "custom":
                    key = tui.inputbox("custom option", "option (key), e.g. --cpus")
                    if not key:
                        continue
                    value = tui.inputbox("custom option", "value (empty allowed)")
                    if value is None:
                        continue
                    ok, msg = model.op_add_option(buf, key.strip(),
                                                  value.strip() or None)
                else:
                    entry = cfg["curated_options"][int(sel[1:])]
                    ok, msg = model.op_add_option(
                        buf, entry[0], (entry[1] if len(entry) > 1 else "") or None)
                if not ok:
                    tui.msgbox("add option", msg)
                    continue
                dirty = True

            elif choice == "edit-option":
                if not buf["options"]:
                    tui.msgbox("edit option", "no active options")
                    continue
                sel = tui.menu("edit option",
                               [("back", "(back to menu)")]
                               + [(str(i), _entry_label(e)
                                   + (" [required]" if e.get("required") else ""))
                                  for i, e in enumerate(buf["options"])],
                               "select an option to edit")
                if sel is None or not sel.isdigit():
                    continue
                entry = buf["options"][int(sel)]
                cur = entry["key"] + (" " + entry["value"] if entry.get("value") else "")
                # a dash-prefixed --inputbox prefill crashes whiptail the
                # same way a dash-prefixed menu item does: show the current
                # value in the prompt and skip the prefill instead.
                prefilled = "" if cur.startswith("-") else cur
                edited = tui.inputbox("edit option",
                                      "option (key + optional value), currently: " + cur,
                                      prefilled)
                if edited is None:
                    continue
                parts = edited.strip().split(" ", 1)
                new_value = parts[1].strip() if len(parts) > 1 and parts[1].strip() else None
                ok, msg = model.op_set_option(buf, sel, parts[0], new_value)
                if not ok:
                    tui.msgbox("edit option", msg)
                    continue
                dirty = True

            elif choice == "remove-option":
                if not buf["options"]:
                    tui.msgbox("remove option", "no active options")
                    continue
                sel = tui.menu("remove option",
                               [("back", "(back to menu)")]
                               + [(str(i), _entry_label(e)
                                   + (" [required]" if e.get("required") else ""))
                                  for i, e in enumerate(buf["options"])],
                               "select an option to remove")
                if sel is None or not sel.isdigit():
                    continue
                ok, msg = model.op_remove_option(buf, sel)
                if not ok:
                    tui.msgbox("remove option", msg)
                    continue
                dirty = True

            elif choice == "run-settings":
                dirty = _run_settings_menu(buf) or dirty

            elif choice == "show-command":
                try:
                    argv, meta = model.build_argv(buf)
                    units = []
                    for entry in buf["options"]:
                        if entry["key"] in model.SPECIAL_KEYS:
                            continue
                        units.append(entry["key"] + (" " + entry["value"]
                                                     if entry.get("value") else ""))
                    units += [f"-e {k}={v}" for k, v in buf["flags"].items()]
                    units.append(meta["image"])
                    relay_port, warn = runner_gen.relay_target(buf)
                    footer = (f"relay: {meta['host']}:{meta['port']} -> container "
                              f"loopback :{relay_port} (baked into the runner, "
                              "started with the container)"
                              + ("\n" + warn.strip() if warn else ""))
                    tui.textbox("command", tui.flow_preview("podman run --rm -i "
                                                            f"--name {meta['name_prefix']}-<hex>",
                                                            units, footer))
                except ValueError as exc:
                    tui.msgbox("command", str(exc))

            elif choice == "save":
                ok, msg = model.save(workspace, buf["name"], buf)
                tui.msgbox("save profile", msg)
                if ok:
                    dirty = False

            elif choice == "save-as":
                new_name = tui.inputbox("copy profile", "new profile name")
                if not new_name:
                    continue
                ok, msg = model.copy(workspace, new_name, buf)
                tui.msgbox("copy profile", msg)
                if ok:
                    loaded = model.load(workspace, new_name)
                    if loaded is not None:
                        buf = copy.deepcopy(loaded)
                    dirty = False

            elif choice == "rename":
                new_name = tui.inputbox("rename profile", f"new name for '{buf['name']}'")
                if not new_name:
                    continue
                ok, msg = model.rename(workspace, buf["name"], new_name, buf)
                tui.msgbox("rename profile", msg)
                if ok:
                    loaded = model.load(workspace, new_name)
                    if loaded is not None:
                        buf = copy.deepcopy(loaded)
                    dirty = False

            elif choice == "load":
                names = model.list_profiles(workspace)
                sel = tui.menu("load profile", [(n, "") for n in names],
                               "select a profile")
                if sel is None:
                    continue
                if dirty and not tui.confirm("load profile",
                                             "discard unsaved changes? (no = stay)"):
                    continue
                loaded, err = model.load_checked(workspace, sel)
                if loaded is None:
                    tui.msgbox("load profile", err or "could not load that profile")
                    continue
                buf = copy.deepcopy(loaded)
                dirty = False

            elif choice == "write":
                if dirty:
                    tui.msgbox("write runner",
                               "profile has unsaved changes - save first, then write")
                    continue
                ok, msg = runner_gen.write_buffer(workspace, buf)
                tui.msgbox("write runner", msg)

            elif choice == "protect":
                on = not bool(buf.get("protected"))
                ok, msg = model.set_protected(workspace, buf["name"], on)
                tui.msgbox("protect profile", msg)
                if ok:
                    buf["protected"] = on

            elif choice == "exit":
                if dirty and not tui.confirm("exit",
                                             "unsaved changes will be lost. exit?"):
                    continue
                return 0
        except RuntimeError as exc:
            try:
                tui.msgbox("ui error", f"dialog failed ({exc}) - back to menu")
            except RuntimeError:
                print(f"edit: {exc}")
                return 1


def _run_settings_menu(buf) -> bool:
    """The typed `run` section menu. Returns dirty."""
    dirty = False
    try:
        resolved, warns = settings.resolve(buf.get("run"))
    except ValueError as exc:
        tui.msgbox("run settings", str(exc))
        return False
    for warn in warns:
        tui.msgbox("run settings", warn)
    explicit = buf.get("run") or {}
    table = settings.table()
    items = [("back", "(back to menu)")]
    for key, spec in table.items():
        value = resolved[key]
        label = settings.text_of(value)
        label += " [default]" if key not in explicit else " [set]"
        items.append((key, f"= {label}  ({spec['help']})"))
    for key in resolved:
        if key not in table:
            items.append((key, f"= {resolved[key]!r}  (unknown: from a newer hctl?)"))
    sel = tui.menu("run settings", items, "select a setting to change")
    if sel is None or sel == "back":
        return False
    if sel not in table:
        if tui.confirm("run settings", f"remove unknown setting '{sel}'?"):
            if model.op_rm_run(buf, sel)[0]:
                dirty = True
        return dirty
    spec = table[sel]
    hint = "bool true/false" if spec["type"] == "bool" \
        else f"int ({spec.get('min')}-{spec.get('max')})"
    cur_text = settings.text_of(resolved[sel])
    value = tui.inputbox(
        f"run {sel}",
        f"{sel} ({hint}), currently {cur_text}; "
        f"empty input unsets it (default {settings.text_of(spec['default'])})",
        cur_text)
    if value is None:
        return False
    if value.strip() == "":
        ok, msg = model.op_rm_run(buf, sel)
    else:
        ok, msg = model.op_set_run(buf, sel, value)
    if not ok:
        tui.msgbox("run settings", msg)
        return False
    return True
