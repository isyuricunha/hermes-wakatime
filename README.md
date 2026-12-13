# Hermes WakaTime

WakaTime activity tracking for [Hermes Agent](https://github.com/NousResearch/hermes-agent).

The plugin observes successful `read_file`, `patch`, and `write_file` tool calls and sends
heartbeats to the **official `wakatime-cli`** in the background.

## Purpose and use cases

Include successful native file operations in WakaTime coding activity while avoiding transcript synchronization. Use the existing official CLI, bounded background delivery, and configured credentials.

Typical use cases:

- Count agent-assisted edits toward project coding activity.
- Track successful file reads and writes inside a Git repository.
- Keep WakaTime heartbeat delivery independent of the agent's tool execution.

## Design

- Uses Hermes' documented `post_tool_call` observer hook.
- Tracks successful `read_file`, `patch`, and `write_file` calls.
- `read_file` sends a normal heartbeat; `patch`/`write_file` send `--write`.
- Repeated reads of the same file are deduplicated for 120 seconds.
- Defaults to WakaTime category `coding` so Hermes activity appears as normal coding time.
- Disables WakaTime CLI transcript AI sync for plugin heartbeats so Hermes activity is not mixed with Claude Code, Codex, or other local agent histories.
- Tracks files inside Git repositories by default.
- Sends the file path to `wakatime-cli`; it does **not** send file contents,
  prompts, model responses, tool results, or conversation history.
- Does not download binaries or handle/store your WakaTime API key.
- Fails open: WakaTime failures never block Hermes or file edits.
- Uses a bounded background queue so network latency does not block the agent.

## Requirements

1. Hermes Agent 1.0.0 or a compatible later 1.x release with native plugin hooks.
2. The official [wakatime-cli](https://github.com/wakatime/wakatime-cli).
3. WakaTime configured normally through `~/.wakatime.cfg` (or your standard
   `WAKATIME_HOME` setup).

The plugin looks for `wakatime-cli` on `PATH`, then common `~/.wakatime/`
locations. You can override the executable path:

```bash
export HERMES_WAKATIME_CLI="$HOME/.wakatime/wakatime-cli"
```

## Install from Git

```bash
hermes plugins install isyuricunha/hermes-wakatime --enable
hermes plugins doctor wakatime --ci
```

For local development, validate without installing:

```bash
hermes plugins validate .
hermes plugins doctor . --ci
python -m unittest discover -s tests -v
```

## Migrating an existing installation

The installed plugin ID is now `wakatime`. Existing installations using `hermes-wakatime` must be migrated explicitly: the native Git updater does not rename non-catalog installations. Back up any plugin-local files, state and configuration first. Stop or disable the old instance using the native plugin manager, migrate its configuration entry and state to the new ID, and install the new name with the instructions above. Do not enable both names at once. Preserve existing state and permissions; do not use a forced reinstall to overwrite a different plugin.

## Update and removal

```bash
hermes plugins update wakatime
hermes plugins disable wakatime
```

## Configuration

All options are optional:

| Variable | Default | Purpose |
| --- | --- | --- |
| `HERMES_WAKATIME_CLI` | auto-detect | Explicit `wakatime-cli` executable |
| `HERMES_WAKATIME_CATEGORY` | `coding` | WakaTime activity category |
| `HERMES_WAKATIME_TIMEOUT` | `30` | CLI timeout in seconds (clamped to 1–120) |
| `HERMES_WAKATIME_TRACK_OUTSIDE_GIT` | `false` | Also track files outside Git repositories |

WakaTime's own include/exclude and privacy settings remain authoritative.

## Optional session activity

All three settings default to false under `plugins.entries.wakatime.settings`. Reload the plugin after changing them.

- `keepalive` lets other tool activity emit a non-write heartbeat for the last tracked file in the same session, for up to seven days. A named session or task is required. The existing `HERMES_WAKATIME_KEEPALIVE` environment variable takes precedence.
- `project_markers` recognizes a `.wakatime-project` file in a parent directory as an additional project boundary.
- `restore_history` works with keepalives. It uses the Hermes read-only persistence API to recover a recent, existing file from up to 128 active rows of the same session after a reload. Recovery requires a session ID and a matching, successful file tool result. Relative paths, unconfirmed requests and incomplete results are skipped. Failed or cancelled events do not trigger keepalives. Missing history leaves the session unattributed.

Keepalives share the 120-second read interval. They send the file path to the configured CLI, never the tool arguments or chat contents. Enable these options only for profiles where that activity should be counted.

## Privacy

A heartbeat invokes approximately:

```text
wakatime-cli \
  --entity /absolute/path/to/file \
  --plugin wakatime/<version> \
  --category coding \
  --sync-ai-disabled \
  --time <event timestamp> \
  [--write]
```

Project, branch, language, privacy rules, offline queueing, and API
authentication are handled by `wakatime-cli` itself.

## Scope

This plugin intentionally does **not** infer file modifications made through
arbitrary `terminal` commands. Tracking those reliably would require guessing
side effects and could create false positives. `read_file` activity is counted with a 120-second per-file dedupe window;
successful `patch` and `write_file` calls are counted as writes.

## License

MIT

## Releases

[![CI](https://github.com/isyuricunha/hermes-wakatime/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/isyuricunha/hermes-wakatime/actions/workflows/test.yml) [![Release](https://img.shields.io/github/v/release/isyuricunha/hermes-wakatime)](https://github.com/isyuricunha/hermes-wakatime/releases)

CI runs offline regression tests against a pinned Hermes runtime. Semantic Release maintains version stamps and the changelog after successful tests on `main`. Releases do not deploy to a running agent.

## Release automation

After the test jobs pass on `main`, the workflow runs `@semantic-release/core` with locked dependencies under `release/`. Conventional Commits determine the next stable version. A release updates the version stamps and changelog, then verifies the Git tag and GitHub release. CI and documentation changes alone do not require a version bump.

Run `node --test release/manifest.test.mjs` from the checkout root with Node.js 26 to check version handling without publishing. After a release, fast-forward a clean development checkout with `git pull --ff-only`. Update the installed plugin separately with `hermes plugins update wakatime`.

If publication stops after a version commit, compare the tested commit, changelog, tag, Git notes and GitHub release before retrying. Restore only missing artifacts from the verified release commit. Never move a published tag.
