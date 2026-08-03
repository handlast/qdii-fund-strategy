"""Tests for live Codex window capture helpers (no GUI required)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "tools" / "codex_option_popup"
sys.path.insert(0, str(PKG))

from capture_live import (  # noqa: E402
    CapturedWindow,
    default_options_for_window,
    parse_numbered_options,
    score_window,
)


class ParseOptionsTests(unittest.TestCase):
    def test_parse_numbered(self):
        text = """
Please choose:
1. Continue
2) Revise plan
3、取消
[4] Always allow
"""
        opts = parse_numbered_options(text)
        ids = [o.id for o in opts]
        self.assertEqual(ids[:4], ["1", "2", "3", "4"])
        self.assertIn("Continue", opts[0].label)

    def test_default_action_required(self):
        w = CapturedWindow(
            hwnd=1,
            pid=2,
            title="[ ! ] Action Required | demo",
            class_name="CASCADIA_HOSTING_WINDOW_CLASS",
            rect=(0, 0, 100, 100),
        )
        opts = default_options_for_window(w)
        self.assertTrue(any(o.id == "1" for o in opts))
        self.assertTrue(w.action_required)

    def test_score_action_required_higher(self):
        a = CapturedWindow(1, 1, "Action Required | x", "CASCADIA_HOSTING_WINDOW_CLASS", (0, 0, 800, 600))
        b = CapturedWindow(2, 1, "notes", "CASCADIA_HOSTING_WINDOW_CLASS", (0, 0, 800, 600))
        self.assertGreater(score_window(a), score_window(b))


class CliSmokeTests(unittest.TestCase):
    def test_module_imports_main(self):
        import capture_live

        self.assertTrue(callable(capture_live.main))


if __name__ == "__main__":
    unittest.main()
