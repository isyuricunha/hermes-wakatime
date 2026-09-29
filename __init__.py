"""WakaTime activity tracking for Hermes Agent.

This plugin observes successful Hermes file reads and mutations and forwards a
minimal heartbeat to the official wakatime-cli. It never sends tool results,
prompts, file contents, or conversation data.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

__version__ = "0.2.2"

_LOG = logging.getLogger("hermes.plugins.wakatime")
_PLUGIN_ID = f"hermes-wakatime/{__version__}"
_TRACKED_TOOLS = frozenset({"read_file", "patch", "write_file"})
_WRITE_TOOLS = frozenset({"patch", "write_file"})
_READ_DEDUPE_SECONDS = 120.0
_QUEUE: queue.Queue[tuple[str, float, bool]] = queue.Queue(maxsize=256)
_READ_LAST_SENT: dict[str, float] = {}
_READ_DEDUPE_LOCK = threading.Lock()
_WORKER_LOCK = threading.Lock()
_WORKER_STARTED = False
_WARNED_NO_CLI = False
_WARNED_QUEUE_FULL = False


def _env_true(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _category() -> str:
    value = (os.getenv("HERMES_WAKATIME_CATEGORY") or "coding").strip()
    return value or "coding"


def _timeout_seconds() -> int:
    raw = (os.getenv("HERMES_WAKATIME_TIMEOUT") or "30").strip()
    try:
        value = int(raw)
    except ValueError:
        value = 30
    return max(1, min(value, 120))


def _resolve_cli() -> str | None:
    """Resolve wakatime-cli without downloading or modifying the host."""
    override = (os.getenv("HERMES_WAKATIME_CLI") or "").strip()
    if override:
        expanded = os.path.expanduser(override)
        if os.path.isabs(expanded) and os.path.isfile(expanded) and os.access(expanded, os.X_OK):
            return expanded
        found = shutil.which(expanded)
        if found:
            return found

    for name in ("wakatime-cli", "wakatime"):
        if found := shutil.which(name):
            return found

    wakatime_home = Path(os.getenv("WAKATIME_HOME") or Path.home())
    base = wakatime_home / ".wakatime"
    candidates = [base / "wakatime-cli", base / "wakatime-cli.exe"]
    if base.is_dir():
        candidates.extend(sorted(base.glob("wakatime-cli-*")))
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _inside_git_repo(path: Path) -> bool:
    """Cheap, side-effect-free repo check that handles .git dirs and worktree files."""
    current = path.parent
    for directory in (current, *current.parents):
        if (directory / ".git").exists():
            return True
    return False


def _resolve_file(args: Any) -> Path | None:
    if not isinstance(args, dict):
        return None

    raw = args.get("path")
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
        return None

    try:
        path = Path(raw).expanduser()
        if not path.is_absolute():
            path = Path.cwd() / path
        path = path.resolve(strict=False)
    except (OSError, RuntimeError, ValueError):
        return None

    if not path.is_file() or ".git" in path.parts:
        return None
    if not _env_true("HERMES_WAKATIME_TRACK_OUTSIDE_GIT") and not _inside_git_repo(path):
        return None
    return path


def _result_failed(result: Any) -> bool:
    """Compatibility fallback for Hermes versions that don't provide status."""
    try:
        parsed = json.loads(result) if isinstance(result, str) else result
    except (json.JSONDecodeError, TypeError):
        return False
    if not isinstance(parsed, dict):
        return False
    if parsed.get("error"):
        return True
    return parsed.get("success") is False


def _build_command(cli: str, path: str, event_time: float, *, is_write: bool) -> list[str]:
    command = [
        cli,
        "--entity",
        path,
        "--plugin",
        _PLUGIN_ID,
        "--sync-ai-disabled",
        "--category",
        _category(),
        "--time",
        f"{event_time:.6f}",
    ]
    if is_write:
        command.append("--write")
    return command


def _send_heartbeat(path: str, event_time: float, *, is_write: bool) -> None:
    global _WARNED_NO_CLI

    cli = _resolve_cli()
    if not cli:
        if not _WARNED_NO_CLI:
            _WARNED_NO_CLI = True
            _LOG.warning(
                "hermes-wakatime: wakatime-cli not found; tracking is inactive. "
                "Install the official WakaTime CLI or set HERMES_WAKATIME_CLI."
            )
        return

    try:
        completed = subprocess.run(
            _build_command(cli, path, event_time, is_write=is_write),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=_timeout_seconds(),
            check=False,
            close_fds=True,
        )
        if completed.returncode != 0:
            _LOG.debug("hermes-wakatime: wakatime-cli exited with code %s", completed.returncode)
    except (OSError, subprocess.TimeoutExpired) as exc:
        _LOG.debug("hermes-wakatime: heartbeat failed: %s", exc)


def _worker() -> None:
    while True:
        path, event_time, is_write = _QUEUE.get()
        try:
            _send_heartbeat(path, event_time, is_write=is_write)
        except Exception:
            _LOG.debug("hermes-wakatime: unexpected heartbeat error", exc_info=True)
        finally:
            _QUEUE.task_done()


def _ensure_worker() -> None:
    global _WORKER_STARTED
    if _WORKER_STARTED:
        return
    with _WORKER_LOCK:
        if _WORKER_STARTED:
            return
        threading.Thread(target=_worker, name="hermes-wakatime", daemon=True).start()
        _WORKER_STARTED = True


def _enqueue(path: Path, event_time: float, *, is_write: bool) -> None:
    global _WARNED_QUEUE_FULL
    _ensure_worker()
    try:
        _QUEUE.put_nowait((str(path), event_time, is_write))
    except queue.Full:
        if not _WARNED_QUEUE_FULL:
            _WARNED_QUEUE_FULL = True
            _LOG.warning("hermes-wakatime: heartbeat queue full; dropping activity until it drains")


def _should_send_read(path: Path, event_time: float) -> bool:
    key = str(path)
    with _READ_DEDUPE_LOCK:
        previous = _READ_LAST_SENT.get(key)
        if previous is not None and event_time - previous < _READ_DEDUPE_SECONDS:
            return False
        _READ_LAST_SENT[key] = event_time
        # Keep the cache bounded during long-lived gateway processes.
        if len(_READ_LAST_SENT) > 2048:
            cutoff = event_time - _READ_DEDUPE_SECONDS
            stale = [item for item, ts in _READ_LAST_SENT.items() if ts < cutoff]
            for item in stale:
                _READ_LAST_SENT.pop(item, None)
        return True


def on_post_tool_call(
    *,
    tool_name: str = "",
    args: Any = None,
    result: Any = None,
    status: str | None = None,
    **_: Any,
) -> None:
    """Track successful Hermes file reads/writes as WakaTime ai-coding activity."""
    if tool_name not in _TRACKED_TOOLS:
        return
    if status not in (None, "", "ok"):
        return
    if not status and _result_failed(result):
        return

    path = _resolve_file(args)
    if path is None:
        return

    event_time = time.time()
    is_write = tool_name in _WRITE_TOOLS
    if not is_write and not _should_send_read(path, event_time):
        return

    _enqueue(path, event_time, is_write=is_write)


def register(ctx) -> None:
    ctx.register_hook("post_tool_call", on_post_tool_call)
