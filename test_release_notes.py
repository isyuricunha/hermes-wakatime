import importlib.util
from pathlib import Path
import unittest
spec=importlib.util.spec_from_file_location("release_notes",Path(__file__).resolve().parent/"scripts/release_notes.py")
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
class ReleaseNotes(unittest.TestCase):
    def test_single_bullet_is_not_consumed(self):
        self.assertEqual(module.notes("# Changelog\n\n## v0.1.2\n\n- First fix\n\n## v0.1.1\n\n- Older fix\n","v0.1.2"),"- First fix\n")
    def test_all_bullets_retained(self):
        self.assertEqual(module.notes("## v0.1.2\n\n- One\n- Two\n","v0.1.2"),"- One\n- Two\n")
    def test_generated_heading(self):
        for title in ("## v0.1.2 (2026-12-03)","## v0.1.2 - 2026-12-03"):
            self.assertEqual(module.notes(title+"\n\n### Bug Fixes\n\n- Fix\n","v0.1.2"),"### Bug Fixes\n\n- Fix\n")
    def test_empty_and_ambiguous_sections(self):
        for text in ("## v0.1.2\n\n## v0.1.1\n- Old", "## v0.1.2\n- One\n## v0.1.2\n- Two"):
            with self.assertRaises(ValueError):module.notes(text,"v0.1.2")
