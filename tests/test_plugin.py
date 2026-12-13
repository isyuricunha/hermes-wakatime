from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("hermes_wakatime_plugin", ROOT / "__init__.py")
plugin = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(plugin)


class FakeContext:
    def __init__(self):
        self.hooks = {}

    def register_hook(self, name, callback):
        self.hooks[name] = callback


class HermesWakaTimeTests(unittest.TestCase):
    def setUp(self):
        plugin._READ_LAST_SENT.clear()

    def test_registers_only_post_tool_call_hook(self):
        ctx = FakeContext()
        plugin.register(ctx)
        self.assertEqual(set(ctx.hooks), {"post_tool_call"})
        self.assertIs(ctx.hooks["post_tool_call"], plugin.on_post_tool_call)

    def test_write_command_contains_write_flag(self):
        cmd = plugin._build_command("/bin/wakatime-cli", "/repo/app.py", 123.5, is_write=True)
        self.assertEqual(cmd[0], "/bin/wakatime-cli")
        self.assertIn("--entity", cmd)
        self.assertIn("/repo/app.py", cmd)
        self.assertIn("--plugin", cmd)
        self.assertIn(f"wakatime/{plugin.__version__}", cmd)
        self.assertIn("--sync-ai-disabled", cmd)
        self.assertIn("--category", cmd)
        self.assertIn("coding", cmd)
        self.assertIn("--write", cmd)

    def test_read_command_has_no_write_flag(self):
        cmd = plugin._build_command("/bin/wakatime-cli", "/repo/app.py", 123.5, is_write=False)
        self.assertNotIn("--write", cmd)

    def test_ignores_non_file_tools_and_errors(self):
        with mock.patch.object(plugin, "_resolve_file") as resolve:
            plugin.on_post_tool_call(tool_name="search_files", args={"path": "/x"}, status="ok")
            plugin.on_post_tool_call(tool_name="patch", args={"path": "/x"}, status="error")
            plugin.on_post_tool_call(tool_name="read_file", args={"path": "/x"}, status="error")
        resolve.assert_not_called()

    def test_old_hermes_error_result_is_not_tracked(self):
        with mock.patch.object(plugin, "_resolve_file") as resolve:
            plugin.on_post_tool_call(
                tool_name="write_file",
                args={"path": "/x"},
                result=json.dumps({"error": "failed"}),
                status=None,
            )
        resolve.assert_not_called()

    def test_tracks_successful_patch_inside_git_repo_as_write(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            target = repo / "app.py"
            target.write_text("print('ok')\n", encoding="utf-8")

            with mock.patch.object(plugin, "_enqueue") as enqueue:
                plugin.on_post_tool_call(
                    tool_name="patch",
                    args={"path": str(target)},
                    result=json.dumps({"success": True}),
                    status="ok",
                )

            enqueue.assert_called_once()
            called_path, event_time = enqueue.call_args.args
            self.assertEqual(called_path, target.resolve())
            self.assertIsInstance(event_time, float)
            self.assertTrue(enqueue.call_args.kwargs["is_write"])

    def test_tracks_successful_read_without_write(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            target = repo / "app.py"
            target.write_text("print('ok')\n", encoding="utf-8")

            with mock.patch.object(plugin, "_enqueue") as enqueue:
                plugin.on_post_tool_call(
                    tool_name="read_file",
                    args={"path": str(target)},
                    result=json.dumps({"content": "ignored"}),
                    status="ok",
                )

            enqueue.assert_called_once()
            self.assertFalse(enqueue.call_args.kwargs["is_write"])

    def test_read_dedupe_suppresses_same_file_within_120_seconds(self):
        path = Path("/repo/app.py")
        self.assertTrue(plugin._should_send_read(path, 1000.0))
        self.assertFalse(plugin._should_send_read(path, 1119.999))
        self.assertTrue(plugin._should_send_read(path, 1120.0))

    def test_write_is_not_affected_by_read_dedupe(self):
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            target = repo / "app.py"
            target.write_text("print('ok')\n", encoding="utf-8")

            with mock.patch.object(plugin, "_enqueue") as enqueue, \
                 mock.patch.object(plugin, "_should_send_read", return_value=False):
                plugin.on_post_tool_call(tool_name="patch", args={"path": str(target)}, status="ok")

            enqueue.assert_called_once()

    def test_outside_git_is_ignored_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "notes.txt"
            target.write_text("hello\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("HERMES_WAKATIME_TRACK_OUTSIDE_GIT", None)
                self.assertIsNone(plugin._resolve_file({"path": str(target)}))

    def test_outside_git_can_be_enabled(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "notes.txt"
            target.write_text("hello\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"HERMES_WAKATIME_TRACK_OUTSIDE_GIT": "true"}):
                self.assertEqual(plugin._resolve_file({"path": str(target)}), target.resolve())

    def test_cli_override_is_honored(self):
        with tempfile.TemporaryDirectory() as td:
            fake = Path(td) / "wakatime-cli"
            fake.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            fake.chmod(0o755)
            with mock.patch.dict(os.environ, {"HERMES_WAKATIME_CLI": str(fake)}):
                self.assertEqual(plugin._resolve_cli(), str(fake))

    def test_send_heartbeat_does_not_use_shell(self):
        with mock.patch.object(plugin, "_resolve_cli", return_value="/bin/wakatime-cli"), \
             mock.patch("subprocess.run") as run:
            run.return_value.returncode = 0
            plugin._send_heartbeat("/repo/a.py", 42.0, is_write=False)

        args, kwargs = run.call_args
        self.assertIsInstance(args[0], list)
        self.assertNotIn("shell", kwargs)
        self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
        self.assertEqual(kwargs["stdout"], subprocess.DEVNULL)
        self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)

class SessionActivityTests(unittest.TestCase):
    def setUp(self):
        plugin._READ_LAST_SENT.clear()

    def test_keepalive_is_scoped_and_deduplicated(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.object(plugin, "_enqueue") as send:
            root = Path(td)
            (root / ".wakatime-project").touch()
            path = root / "sample.py"
            path.touch()
            cb = plugin._observer(keepalive=True, project_markers=True, restore_history=False)
            with mock.patch.object(plugin.time, "time", side_effect=[1, 2, 150, 151, 152]):
                cb(tool_name="read_file", session_id="a", args={"path": str(path)}, status="ok")
                cb(tool_name="terminal", session_id="a")
                cb(tool_name="terminal", session_id="b")
                cb(tool_name="terminal")
                self.assertEqual(send.call_count, 1)
                cb(tool_name="terminal", session_id="a")
                self.assertEqual(send.call_count, 2)
                self.assertEqual(send.call_args.args[0], path.resolve())
                self.assertFalse(send.call_args.kwargs["is_write"])

    def test_history_opt_in_and_negative_cache(self):
        with mock.patch.object(plugin, "_recent_file", return_value=None) as history:
            plain = plugin._observer(keepalive=True, project_markers=False, restore_history=False)
            plain(tool_name="terminal", session_id="one")
            history.assert_not_called()
            restore = plugin._observer(keepalive=True, project_markers=False, restore_history=True)
            restore(tool_name="terminal", session_id="two")
            restore(tool_name="terminal", session_id="two")
            history.assert_called_once()
            self.assertEqual(history.call_args.args[0], "two")


    def test_tasks_and_failed_calls_do_not_read_history(self):
        with mock.patch.object(plugin, "_recent_file") as history:
            cb = plugin._observer(keepalive=True, project_markers=True, restore_history=True)
            cb(tool_name="terminal", task_id="session-name")
            cb(tool_name="read_file", status="blocked", session_id="x")
            cb(tool_name="terminal", status="cancelled", session_id="x")
            cb(tool_name="terminal", result={"error": "denied"}, session_id="x")
            history.assert_not_called()

    def test_unconfirmed_file_requests_are_ignored(self):
        from types import SimpleNamespace
        def row(body, disposition=None):
            return SimpleNamespace(tool_name="read_file", content=body, effect_disposition=disposition)
        ok = {"total_lines": 1, "content": "x"}
        for result in (None, row("truncated"), row({"error": "denied"}), row(ok, "none"), row(ok, "unknown")):
            self.assertFalse(plugin._confirmed_result(result, "read_file"))
        self.assertFalse(plugin._confirmed_result(row(ok), "patch"))
        self.assertTrue(plugin._confirmed_result(row(ok), "read_file"))


if __name__ == "__main__":
    unittest.main()
