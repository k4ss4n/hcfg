# hprofile — profiles and runner export

Profile management and runner export. Reads the flag catalog that
`hflags` produces, owns `<workspace>/profiles/*.json`, and generates the
standalone runner scripts that `hctl` starts and stops.

## Usage

    bin/hprofile init                     seed workspace/config/hprofile.json
    bin/hprofile list                     profiles, with protected marker
    bin/hprofile show NAME [--json]       full profile
    bin/hprofile create NAME [--from P]   new profile (template from config.default_profile)
    bin/hprofile copy SRC DST [--force]
    bin/hprofile rename OLD NEW
    bin/hprofile delete NAME              refuses protected profiles
    bin/hprofile protect NAME [true|false]
    bin/hprofile edit NAME                interactive TUI (whiptail + picker)
    bin/hprofile list-flags / list-options NAME
    bin/hprofile add-flag NAME KEY [VALUE]
    bin/hprofile set-flag NAME OLD NEW [VALUE]
    bin/hprofile rm-flag NAME KEY
    bin/hprofile add-option NAME KEY [VALUE]
    bin/hprofile set-option NAME IDENT [VALUE]   # value-only edit; IDENT = index or unique key
    bin/hprofile rm-option NAME IDENT
    bin/hprofile show-run NAME [--json]   run settings, resolved vs defaults
    bin/hprofile set-run NAME KEY VALUE   validated against the settings table
    bin/hprofile rm-run NAME KEY
    bin/hprofile write NAME [--check]     export runners/NAME_runner.py
    bin/hprofile show-command NAME        the podman command the runner will run

Exit codes everywhere: `0` ok, `1` refused/error (one line, on stdout),
`2` usage, `130` cancelled interaction.

## How the pieces fit

- **Flag catalog** comes from `<workspace>/flags.json` (hflags' file
  contract). A missing catalog is an error that names `hflags update` —
  this tool never invents flag documentation.
- **Flag picker** delegates to `hflags pick --json` when the binary is
  resolvable (`HFLAGS_BIN`, the sibling tool checkout, or `PATH`);
  otherwise it falls back to a local whiptail menu reading the same
  catalog.
- **Run settings** (`viewer`, `ready_timeout`, ...) are defined in
  [`../schemas/run-settings.schema.json`](../schemas/run-settings.schema.json)
  (override: `HCFG_RUN_SETTINGS_SCHEMA`). Defaults live there, not in
  profiles: saving a profile never materializes a default. `hctl` owns
  what each setting *does*; this tool only edits and validates values.
- **Export** renders `runners/NAME_runner.py` from
  `hprofile/templates/runner.py.tmpl`: stdlib-only, config baked in,
  hardened (`--network=none`, read-only model mounts,
  `no-new-privileges`, host relay on loopback). The generated runner is
  a deliverable of this tool and a *file contract* for `hctl` — after
  export the tools never touch each other's internals again.

## Config (optional, gitignored)

`<workspace>/config/hprofile.json` (schema in
`schemas/config.schema.json`, example in `config.example.json`): image,
`models_dir`, `xrt_dir`, accel device, curated option/flag lists,
default profile. `init` seeds it from `config.example.json`; edit
before real use.

## Protected profiles

`protected: true` refuses every mutation path (edit, flag/option/run
edits, rename, delete) and is re-checked against the file at save time —
an editor buffer opened before protection cannot overwrite it. Copying a
protected profile is allowed; the copy comes out unprotected.

## Dependencies

Python 3.10+ stdlib; `whiptail` for the interactive editor, `fzf` /
`whiptail` for pickers (all optional for headless verbs). Tests:
`pytest` (dev-only).

## Tests

    pytest hprofile        # ~6 s, includes scripted-whiptail TUI sessions
