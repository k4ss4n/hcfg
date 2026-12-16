# Workspace contract

All mutable state of the three tools lives in one **workspace**
directory. The tools never write anywhere else (scratch files excepted,
and only the TUI scratch the terminal needs).

## Resolution (first match wins)

1. `--workspace DIR` command-line option (top-level, before the subcommand)
2. `$HCFG_WORKSPACE` (absolute path; set this per test or per deployment)
3. default: `hworkspace/` next to the `hcfg/` library directory (the
   repo root)

Vendored setups: the default lands next to wherever the `hcfg/` library
was placed — set `$HCFG_WORKSPACE` (or use `--workspace`) to make the
location explicit there.

Per-tool overrides exist for advanced setups:
`HFLAGS_CATALOG`, `HPROFILE_PROFILES_DIR`, `HPROFILE_RUNNERS_DIR`,
`HCTL_RUNNERS_DIR`. A tool creates the directories it needs on first use.

## Layout

```
hworkspace/
  flags.json                     flag catalog        (hflags writes)
  profiles/<name>.json           runner profiles     (hprofile reads+writes)
  runners/<name>_runner.py       generated runners  (hprofile writes)
  runners/<name>.sock            control socket     (the runner binds it)
  runners/<name>.log             runner output log  (written by `hctl start`)
  runners/lifecycle.log          append-only journal  (runner + hctl + hctl-mcp)
  config/hflags.json             local config, hflags   (user writes; see the tool's config.example.json)
  config/hprofile.json           local config, hprofile
  config/hctl.json               local config, hctl
```

`config/`, `flags.json`, `profiles/` and `runners/` are local state and
gitignored; their **schemas** are committed (`../` plus each tool's
`schemas/config.schema.json`).

## Rules

- Tools must work on any machine with an empty workspace: absent config
  files mean documented generic defaults, never a crash and never a
  machine-specific value baked into code.
- `runners/` is written by two owners on purpose: hprofile creates the
  runner files, the runners themselves create the sockets/logs. Ownership
  of individual files never overlaps.
- `<name>` is `[A-Za-z0-9._-]+` (no path separators, not `.`/`..`); tools
  accept names with or without a `.json` suffix and normalize.
