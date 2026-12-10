"""Offline regression checks for the installed Hermes plugin contract."""
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import tempfile
import os

spec = importlib.util.spec_from_file_location("compat_plugin", Path(__file__).resolve().parents[1] / "__init__.py", submodule_search_locations=[str(Path(__file__).resolve().parents[1])])
plugin = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = plugin
spec.loader.exec_module(plugin)

class CompatibilityTests(unittest.TestCase):
    def test_heartbeat_only_classifies_successful_tool_results(self):
        self.assertTrue(plugin._result_failed('{"success": false}'))
        self.assertTrue(plugin._result_failed({"error": "fixture"}))
        self.assertFalse(plugin._result_failed({"success": True}))
        command = plugin._build_command("wakatime-cli", "/tmp/fixture.py", 123.0, is_write=True)
        self.assertIn("--write", command)
        self.assertIn("--sync-ai-disabled", command)
        self.assertNotIn("--write", plugin._build_command("wakatime-cli", "/tmp/fixture.py", 123.0, is_write=False))
