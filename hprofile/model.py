"""The profile model: format, storage, and the pure mutation ops.

Format (see ../schemas/profile.schema.json - committed, machine-readable):
  name        profile name (== filename stem under workspace/profiles/)
  protected   true refuses every mutation (copy stays allowed)
  options     ordered list of {key, value?, required?} entries. The five
              special keys (image/models_dir/name_prefix/host/port) are
              consumed by the runner template; every other entry is
              appended to the podman command verbatim. required entries
              cannot be removed.
  flags       {HALOGEN_*: value} env pairs passed as podman -e args.
  run         hctl's typed settings (see settings.py).

Design rule inherited from the original tool: values are never judged -
this tool manages the config, halogen and podman own its semantics. The
one exception is the `run` section (this tool owns how it is edited, hctl
owns what it means), and the one CAUTION (never a refusal): smuggling
HALOGEN_API_PORT in as a raw podman option would leave the relay behind,
so the ops point at the supported flag path instead.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from hcfg import settings

SPECIAL_KEYS = ("image", "models_dir", "name_prefix", "host", "port")

NAME_RE = re.compile(r"[A-Za-z0-9._-]+")


# --- names and paths -------------------------------------------------------

def sanitize_name(name: str) -> str | None:
    """Accept 'foo', 'foo.json', 'foo.rjs', './profiles/foo.json' -> 'foo'.
    Returns None for anything that is not a bare safe name."""
    name = os.path.basename(str(name).strip().rstrip("/"))
    name = re.sub(r"\.(json|rjs)$", "", name)
    if not NAME_RE.fullmatch(name) or name in (".", ".."):
        return None
    return name


def profile_path(workspace, name: str) -> Path:
    return workspace.profiles_dir / f"{name}.json"


def list_profiles(workspace) -> list[str]:
    return sorted(p.stem for p in workspace.profiles_dir.glob("*.json"))


# --- load / save -----------------------------------------------------------

def load_checked(workspace, name: str) -> tuple[dict | None, str]:
    """Load a profile as (profile | None, human-readable error). Validates
    structure and the run section so callers surface one clean line."""
    clean = sanitize_name(name)
    if clean is None:
        return None, "invalid profile name (letters, digits, . _ - only)"
    path = profile_path(workspace, clean)
    if not path.is_file():
        return None, f"profile '{clean}' not found (check {workspace.profiles_dir})"
    try:
        prof = json.loads(path.read_text())
    except (json.JSONDecodeError, OSError) as exc:
        return None, f"profiles/{clean}.json is not valid JSON ({str(exc)[:90]})"
    err = validate(prof)
    if err:
        return None, f"profiles/{clean}.json: {err}"
    prof["name"] = clean  # the path is the truth even if the field drifted
    return prof, ""


def load(workspace, name: str) -> dict | None:
    prof, _ = load_checked(workspace, name)
    return prof


def validate(prof) -> str:
    """Structural validation on read ('' = ok). Values stay unjudged except
    the typed run section - the file format is the contract."""
    if not isinstance(prof, dict):
        return "must contain a JSON object"
    if not isinstance(prof.get("options"), list):
        return "missing or non-list 'options'"
    for entry in prof["options"]:
        if not isinstance(entry, dict) or not entry.get("key"):
            return "every option needs a non-empty 'key'"
    if not isinstance(prof.get("flags", {}), dict):
        return "'flags' must be an object"
    try:
        settings.resolve(prof.get("run"))
    except ValueError as exc:
        return str(exc)
    return ""


def _write(workspace, name: str, prof: dict) -> tuple[bool, str]:
    path = profile_path(workspace, name)
    workspace.ensure(path.parent)
    path.write_text(json.dumps(prof, indent=2) + "\n")
    return True, f"saved profiles/{name}.json"


def save(workspace, name: str, prof: dict) -> tuple[bool, str]:
    """Save an existing profile; refuses while protected is set. The guard
    reads the STORED profile: a buffer opened before someone protected the
    file must not be able to overwrite the protected one."""
    clean = sanitize_name(name)
    if clean is None:
        return False, "invalid profile name"
    stored, _ = load_checked(workspace, clean)
    if (stored or {}).get("protected") or prof.get("protected"):
        return False, f"profile '{clean}' is protected - copy it or clear protection"
    out: dict = dict(prof, name=clean)
    out.setdefault("run", {})
    return _write(workspace, clean, out)


def copy(workspace, name: str, prof: dict) -> tuple[bool, str]:
    """Create a new-named profile from the buffer; never overwrites.
    Copies are writable even when the source is protected."""
    clean = sanitize_name(name)
    if clean is None:
        return False, "invalid name (letters, digits, . _ - only, no paths)"
    path = profile_path(workspace, clean)
    if path.is_file():
        return False, (f"a profile named '{clean}' already exists - choose "
                       "another name, or load it to edit it")
    out: dict = dict(prof, name=clean, protected=False)
    out.setdefault("run", {})
    workspace.ensure(path.parent)
    path.write_text(json.dumps(out, indent=2) + "\n")
    return True, f"saved profiles/{clean}.json"


def rename(workspace, old: str, new: str, prof: dict) -> tuple[bool, str]:
    """profiles/<old>.json -> profiles/<new>.json (buffer contents win).
    Never overwrites; protected profiles cannot be renamed - they must keep
    their name. As with save, the guard reads the stored file, not the
    caller's buffer."""
    old_clean, new_clean = sanitize_name(old), sanitize_name(new)
    if old_clean is None or new_clean is None:
        return False, "invalid profile name"
    stored, _ = load_checked(workspace, old_clean)
    if (stored or {}).get("protected") or prof.get("protected"):
        return False, f"profile '{old_clean}' is protected - copy it instead"
    src, dst = profile_path(workspace, old_clean), profile_path(workspace, new_clean)
    if not src.is_file():
        return False, f"profile '{old_clean}' not found"
    if dst.exists():
        return False, f"a profile named '{new_clean}' already exists"
    out: dict = dict(prof, name=new_clean)
    out.setdefault("run", {})
    dst.write_text(json.dumps(out, indent=2) + "\n")
    os.remove(src)
    return True, f"renamed profiles/{old_clean}.json -> profiles/{new_clean}.json"


def delete(workspace, name: str) -> tuple[bool, str]:
    clean = sanitize_name(name)
    if clean is None:
        return False, "invalid profile name"
    path = profile_path(workspace, clean)
    if not path.is_file():
        return False, f"profile '{clean}' not found"
    prof = load(workspace, clean)
    if prof and prof.get("protected"):
        return False, f"profile '{clean}' is protected - clear protection first"
    os.remove(path)
    return True, f"deleted profiles/{clean}.json"


def set_protected(workspace, name: str, on: bool) -> tuple[bool, str]:
    """Toggle the protection flag (the only op allowed on a protected file
    besides copy: unprotecting has to be possible). The name goes through
    sanitize_name like every other path op - passing the raw name to
    profile_path here once let `protect ../../x` write outside profiles/."""
    clean = sanitize_name(name)
    if clean is None:
        return False, "invalid profile name"
    prof = load(workspace, clean)
    if prof is None:
        return False, f"profile '{clean}' not found"
    if bool(prof.get("protected")) == on:
        return True, f"profile '{clean}' is already {'protected' if on else 'unprotected'}"
    prof["protected"] = on
    path = profile_path(workspace, clean)
    try:
        workspace.ensure(path.parent)
        path.write_text(json.dumps(prof, indent=2) + "\n")
    except OSError as exc:
        return False, f"could not write profiles/{clean}.json: {exc}"
    return True, f"profile '{clean}' {'protected' if on else 'unprotected'}"


# --- creation ---------------------------------------------------------------

def port_free(port: int) -> bool:
    """Whether this host could still bind the wildcard on that port.
    init/create run on the target host, so the answer is honest there."""
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("", port))
        return True
    except OSError:
        return False


def autopick_port(profile: dict):
    """Seeding-time port fix: a blank profile copying a default port that
    is already taken on THIS host would produce a runner that dies on
    bind. Move to the next free port (up to +50) and return a note;
    returns None when the port was free. Never fails: if the whole window
    is taken the port stays as seeded, with a note."""
    for entry in profile.get("options", []):
        if entry.get("key") != "port":
            continue
        try:
            base = int(entry["value"])
        except (TypeError, ValueError):
            return None
        if port_free(base):
            return None
        for candidate in range(base + 1, base + 51):
            if port_free(candidate):
                entry["value"] = str(candidate)
                return f"port {base} is busy on this host, seeded {candidate} instead"
        return f"port {base} is busy and {base + 1}-{base + 50} are too; kept {base}"
    return None


def blank_profile(name: str, cfg: dict) -> dict:
    """Skeleton created by `create`: the five required fields seeded from
    the local config, plus the config's seed flags (may be empty)."""
    options = [{"key": k, "value": v, "required": True} for k, v in (
        ("image", cfg["image"]),
        ("models_dir", cfg["models_dir"]),
        ("name_prefix", f"halogen-{name}"),
        ("host", "0.0.0.0"),
        ("port", str(cfg.get("port", "8731"))),
    )]
    # Curated extras from the config, skipping the five runner fields
    # (already seeded above) - this is what the TUI's "add option" presets
    # also offer.
    for entry in cfg["curated_options"]:
        key = entry[0]
        if key in SPECIAL_KEYS:
            continue
        item = {"key": key}
        if len(entry) > 1 and entry[1]:
            item["value"] = entry[1]
        options.append(item)
    return {"name": name, "protected": False, "options": options,
            "flags": dict(cfg.get("default_flags") or {}), "run": {}}


# --- mutation ops: pure edits of a loaded profile --------------------------
# Frontends (TUI menus, headless CLI, the MCP bridge) call load -> op ->
# save. Ops never touch disk; they return (ok, message).

def _api_port_caution(*parts) -> str:
    joined = " ".join(str(p) for p in parts if p)
    return (" - note: HALOGEN_API_PORT is a flag, not an option - set it "
            "with add-flag/set-flag and the runner relay follows it "
            "automatically" if "HALOGEN_API_PORT" in joined else "")


def op_add_flag(prof, key, value=""):
    if key in prof["flags"]:
        return False, f"flag '{key}' already set - use set-flag"
    prof["flags"][key] = value
    return True, f"added flag {key}={value}"


def op_set_flag(prof, key, value):
    if key not in prof["flags"]:
        return False, f"flag '{key}' not active - use add-flag"
    prof["flags"][key] = value
    return True, f"flag {key} set to '{value}'"


def op_remove_flag(prof, key):
    if key not in prof["flags"]:
        return False, f"flag '{key}' not active"
    del prof["flags"][key]
    return True, f"removed flag {key}"


def op_set_run(prof, key, value):
    """Set one run setting. `value` may be text (coerced via the schema) or
    already typed. Only schema-known keys: current tooling must not invent
    keys - new ones arrive with a future hctl, not from guesswork."""
    if key not in settings.table():
        known = ", ".join(sorted(settings.table()))
        return False, f"unknown setting '{key}' (known: {known})"
    if isinstance(value, str):
        value, err = settings.coerce(key, value)
        if err:
            return False, err
    else:
        err = settings.check(settings.table()[key], value)
        if err:
            return False, f"run {err}"
    prof.setdefault("run", {})[key] = value
    return True, f"run {key} = {settings.text_of(value)}"


def op_rm_run(prof, key):
    """Unset an explicit value (works for unknown keys too, as cleanup)."""
    section = prof.get("run") or {}
    if key not in section:
        return False, f"run '{key}' was not set explicitly (default applies)"
    del section[key]
    spec = settings.table().get(key)
    back = f" - default {settings.text_of(spec['default'])} applies" if spec else ""
    return True, f"run {key} unset{back}"


def op_add_option(prof, key, value=None):
    if not key:
        return False, "option needs a key"
    entry = {"key": key}
    if value:
        entry["value"] = value
    if key in SPECIAL_KEYS:
        entry["required"] = True
    prof["options"].append(entry)
    return True, (f"added option {key}{' ' + value if value else ''}"
                  + _api_port_caution(key, value))


def option_index(prof, ident):
    """Resolve an option id: list index or a key that matches exactly once."""
    if str(ident).isdigit():
        idx = int(ident)
        if 0 <= idx < len(prof["options"]):
            return idx, ""
        return None, f"no option {idx} (profile has {len(prof['options'])})"
    matches = [i for i, e in enumerate(prof["options"]) if e["key"] == ident]
    if len(matches) == 1:
        return matches[0], ""
    if not matches:
        return None, f"no option '{ident}'"
    return None, f"key '{ident}' matches {len(matches)} options - use the index"


def op_set_option(prof, ident, key, value=None):
    idx, err = option_index(prof, ident)
    if idx is None:
        return False, err
    if not key:
        return False, "option needs a key"
    entry = prof["options"][idx]
    entry["key"] = key
    if value:
        entry["value"] = value
    else:
        entry.pop("value", None)
    return True, (f"option {idx} set to {key}{' ' + value if value else ''}"
                  + _api_port_caution(key, value))


def op_set_value(prof, ident, value=None):
    """CLI-facing setter: replace one option's VALUE, keeping its key
    (renaming keys stays an editor op, where you see what you overwrite)."""
    idx, err = option_index(prof, ident)
    if idx is None:
        return False, err
    entry = prof["options"][idx]
    if value:
        entry["value"] = value
    else:
        entry.pop("value", None)
    return True, (f"option {idx} ({entry['key']}) = {value or '(no value)'}"
                  + _api_port_caution(entry["key"], value))


def op_remove_option(prof, ident):
    idx, err = option_index(prof, ident)
    if idx is None:
        return False, err
    entry = prof["options"][idx]
    if entry.get("required"):
        return False, (f"{entry['key']} is required for a working runner "
                       "and cannot be removed")
    prof["options"].pop(idx)
    return True, f"removed option {idx} ({entry['key']})"


# --- command building (shared by show-command and the exporter) ------------

def runner_meta(prof) -> dict:
    """Pull the five runner fields out of the options list."""
    meta = {}
    for entry in prof["options"]:
        if entry["key"] in SPECIAL_KEYS:
            meta[entry["key"]] = entry.get("value", "")
    return meta


def build_argv(prof) -> tuple[list[str], dict]:
    """Argv the generated runner will build. --name uses a literal
    placeholder (the real runner appends a random hex)."""
    meta = runner_meta(prof)
    for key in SPECIAL_KEYS:
        if not meta.get(key):
            raise ValueError(f"profile is missing required field {key}")
    # podman is the only engine (upstream doctrine, ADR-4).
    argv = ["podman", "run", "--rm", "-i",
            "--name", f"{meta['name_prefix']}-<hex>",
            "-v", f"{os.path.expanduser(meta['models_dir'])}:/models:ro"]
    for entry in prof["options"]:
        if entry["key"] in SPECIAL_KEYS:
            continue
        argv.append(entry["key"])
        if entry.get("value"):
            argv.append(entry["value"])
    security_baseline(argv, prof["options"])
    for flag, value in prof["flags"].items():
        argv += ["-e", f"{flag}={value}"]
    argv.append(meta["image"])
    return argv, meta


# Hardening defaults (the template applies the identical rule): the
# generated runner documents --network=none and no-new-privileges as
# guaranteed, so a profile that dropped the curated option still cannot
# ship an unnetworked-off or privilege-escalatable container. An explicit
# profile option wins (operator override), absence never downgrades.
_SECURITY_DEFAULTS = [("--network", "none"),
                      ("--security-opt", "no-new-privileges")]


def security_baseline(argv, options):
    """Append the hardening defaults an explicit profile option did not
    already express. Detection is value-aware, not key-only:
    --network counts as expressed in BOTH `--network X` and `--network=X`
    spellings (the profile's network wins, no conflicting duplicate), and
    no-new-privileges counts only when that VALUE is actually present -
    another --security-opt (e.g. seccomp=unconfined) must not mask it away.
    The runner template mirrors this function exactly (pinned by
    tests/test_export.py)."""
    keys = {entry["key"].split("=", 1)[0] for entry in options}
    # Only --security-opt VALUES can express no-new-privileges: an unrelated
    # option whose value merely contains the phrase (--label comment=...)
    # must not silence the hardening.
    sec = " ".join(f"{entry['key']} {entry.get('value', '')}"
                   for entry in options
                   if entry["key"].split("=", 1)[0] == "--security-opt")
    if "--network" not in keys:
        argv += ["--network", "none"]
    if "no-new-privileges" not in sec:
        argv += ["--security-opt", "no-new-privileges"]
    return argv
