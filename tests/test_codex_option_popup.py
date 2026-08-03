"""Tests for Codex option popup (headless / non-GUI paths)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POPUP = ROOT / "tools" / "codex_option_popup" / "popup.py"
sys.path.insert(0, str(POPUP.parent))

from popup import (  # noqa: E402
    Option,
    find_option,
    format_result,
    load_payload_from_json,
    normalize_options,
    parse_option_token,
)


class ParseTests(unittest.TestCase):
    def test_parse_pipe(self):
        o = parse_option_token("1|继续执行|保持当前计划")
        self.assertEqual(o.id, "1")
        self.assertEqual(o.label, "继续执行")
        self.assertEqual(o.description, "保持当前计划")

    def test_parse_recommended(self):
        o = parse_option_token("!2|采用方案B")
        self.assertTrue(o.recommended)
        self.assertEqual(o.id, "2")

    def test_normalize_marks_first_recommended(self):
        opts = normalize_options(
            [Option("1", "A"), Option("2", "B")]
        )
        self.assertTrue(opts[0].recommended)
        self.assertFalse(opts[1].recommended)

    def test_json_payload(self):
        title, prompt, opts = load_payload_from_json(
            {
                "title": "确认",
                "prompt": "选一个",
                "options": [
                    {"id": "1", "label": "同意", "recommended": True},
                    {"id": "2", "label": "拒绝"},
                ],
            }
        )
        self.assertEqual(title, "确认")
        self.assertEqual(prompt, "选一个")
        self.assertEqual([o.id for o in opts], ["1", "2"])
        self.assertTrue(opts[0].recommended)

    def test_format_json(self):
        o = Option("3", "改方案", "desc", True)
        data = json.loads(format_result(o, "json"))
        self.assertEqual(data["id"], "3")
        self.assertEqual(data["label"], "改方案")

    def test_find_by_index(self):
        opts = normalize_options([Option("a", "A"), Option("b", "B")])
        self.assertEqual(find_option(opts, "2").id, "b")


class CliTests(unittest.TestCase):
    def _run(self, *args: str, input_text: str | None = None) -> subprocess.CompletedProcess:
        cmd = [sys.executable, str(POPUP), *args]
        return subprocess.run(
            cmd,
            input=input_text,
            text=True,
            capture_output=True,
            encoding="utf-8",
            cwd=str(ROOT),
            check=False,
        )

    def test_headless_check(self):
        r = self._run(
            "--headless-check",
            "-o",
            "1|继续",
            "-o",
            "2|取消",
            "-p",
            "确认吗？",
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data["prompt"], "确认吗？")
        self.assertEqual(len(data["options"]), 2)

    def test_auto_select_id(self):
        r = self._run(
            "--auto-select",
            "2",
            "-o",
            "1|继续",
            "-o",
            "!2|取消",
            "--format",
            "id",
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "2")

    def test_auto_select_json_format(self):
        r = self._run(
            "--auto-select",
            "1",
            "-o",
            "1|同意|go",
            "-o",
            "2|拒绝",
            "--format",
            "json",
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data["label"], "同意")

    def test_stdin_json_auto_select(self):
        payload = json.dumps(
            {
                "prompt": "选操作",
                "options": [
                    {"id": "1", "label": "A"},
                    {"id": "2", "label": "B", "recommended": True},
                ],
            },
            ensure_ascii=False,
        )
        r = self._run("--stdin-json", "--auto-select", "2", "--format", "label", input_text=payload)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "B")

    def test_unknown_auto_select(self):
        r = self._run("--auto-select", "9", "-o", "1|A")
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
