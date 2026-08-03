from pathlib import Path
import json
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "codex_option_popup"))
from capture_live import extract_consecutive_options, find_native_options_from_sessions, build_options, CapturedWindow
from popup import Option


class NativeOptionFillTests(unittest.TestCase):
    def test_docs_list_rejected(self):
        docs = "### 做什么\n1. 自动找到窗口\n2. 截图\n3. 点选"
        self.assertEqual(extract_consecutive_options(docs), [])

    def test_extract_consecutive(self):
        text = "请选择:\n1. 继续执行\n2. 修改方案\n3. 取消\n其他 9. 噪声"
        opts = extract_consecutive_options(text)
        self.assertEqual([o.id for o in opts], ["1", "2", "3"])
        self.assertIn("继续", opts[0].label)

    def test_session_file_options(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            day = root / "2026" / "07" / "15"
            day.mkdir(parents=True)
            f = day / "rollout-test.jsonl"
            lines = [
                {"type": "session_meta", "payload": {"cwd": r"D:\\CLAUDE工作区\\金融", "id": "x"}},
                {
                    "type": "event_msg",
                    "payload": {
                        "type": "agent_message",
                        "text": "请确认:\n1. 同意并继续\n2. 再检查\n3. 取消",
                    },
                },
            ]
            f.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n", encoding="utf-8")
            opts, src = find_native_options_from_sessions(prefer_substr="金融", sessions_root=root)
            self.assertEqual([o.id for o in opts], ["1", "2", "3"])
            self.assertIn("同意", opts[0].label)
            self.assertIn("session:", src)

    def test_build_options_explicit_still_wins(self):
        w = CapturedWindow(1, 1, "金融", "CASCADIA_HOSTING_WINDOW_CLASS", (0, 0, 10, 10))
        opts, meta = build_options(w, None, [Option("1", "A"), Option("2", "B")], prefer_substr="金融")
        self.assertEqual([o.label for o in opts], ["A", "B"])
        self.assertIn("显式", meta)


if __name__ == "__main__":
    unittest.main()
