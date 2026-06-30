"""双模型打分对比：mimo vs gemma4。

用法:
    python scripts/compare_llm_scores.py              # 默认最近1天
    python scripts/compare_llm_scores.py --days 3     # 最近3天
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
import sys
from datetime import date, timedelta
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR

RAW_NEWS_DIR = DATA_DIR / "news" / "raw"

# Legacy alias
SIGNAL_POLICY_DIR = RAW_NEWS_DIR

PROVIDERS = {
    "openai": "mimo",
    "ollama": "gemma4",
}


def run_llm_batch(items: list[dict], provider: str, macro_context: str = "") -> str:
    """在子进程中用指定provider跑LLM-1，返回JSON字符串。"""
    # 写临时文件传数据
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False)
        tmp_path = f.name

    try:
        code = (
            "import json, sys\n"
            "sys.stdout.reconfigure(encoding='utf-8')\n"
            f"sys.path.insert(0, r'{_ROOT}')\n"
            "from tools.policy_mine import llm_analyze_policy_batch\n"
            f"with open(r'{tmp_path}', 'r', encoding='utf-8') as f:\n"
            "    items = json.load(f)\n"
            f"results = llm_analyze_policy_batch(items, macro_context='{macro_context}')\n"
            "print(json.dumps(results, ensure_ascii=False))\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True, text=True, encoding="utf-8",
            cwd=str(_ROOT), timeout=300,
            env={**os.environ, "LLM_PROVIDER": provider},
        )
        if result.returncode != 0:
            raise RuntimeError(f"[{provider}] {result.stderr[-500:]}")
        return result.stdout.strip()
    finally:
        os.unlink(tmp_path)


def run_comparison(days: int = 1) -> None:
    today = date.today()

    for d in range(days):
        target = today - timedelta(days=d)
        signal_file = SIGNAL_POLICY_DIR / f"{target.isoformat()}.json"
        if not signal_file.exists():
            print(f"  {target}: no data, skip")
            continue

        data = json.loads(signal_file.read_text("utf-8"))
        raw_items = data.get("items", [])
        if not raw_items:
            print(f"  {target}: 0 items, skip")
            continue

        print(f"\n{'='*90}")
        print(f"Date: {target}  Items: {len(raw_items)}")
        print(f"{'='*90}")

        all_rows = []
        for provider, label in PROVIDERS.items():
            print(f"\n  [{label}] analyzing...")
            try:
                stdout = run_llm_batch(raw_items, provider)
                results = json.loads(stdout)
                for r in results:
                    cls = r.get("classification", "unknown")
                    score = r.get("adjusted_score", 0)
                    direction = r.get("direction", "?")
                    reason = r.get("classify_reason", "")[:70]
                    title = r.get("title", "")[:45]
                    flag = "[+++]" if "real" in cls else "[---]"
                    print(f"    {flag} {title}  score={score} dir={direction}")
                    print(f"         {cls}: {reason}")
                    all_rows.append({
                        "date": str(target),
                        "model": label,
                        "title": r.get("title", ""),
                        "classification": cls,
                        "score": score,
                        "direction": direction,
                        "reason": r.get("classify_reason", ""),
                    })
            except Exception as e:
                print(f"    [ERROR] {e}")

        # comparison
        print(f"\n  --- comparison ---")
        mimo_rows = [r for r in all_rows if r["model"] == "mimo"]
        gemma_rows = [r for r in all_rows if r["model"] == "gemma4"]
        for m, g in zip(mimo_rows, gemma_rows):
            title = m["title"][:40]
            agree = "OK" if m["classification"] == g["classification"] else "!!"
            print(f"  [{agree}] {title}")
            print(f"       mimo:  {m['classification']:<20} score={m['score']:<5} {m['reason'][:50]}")
            print(f"       gemma: {g['classification']:<20} score={g['score']:<5} {g['reason'][:50]}")


def main() -> None:
    parser = argparse.ArgumentParser(description="dual-model score comparison")
    parser.add_argument("--days", type=int, default=1, help="compare last N days")
    args = parser.parse_args()
    run_comparison(args.days)


if __name__ == "__main__":
    main()
