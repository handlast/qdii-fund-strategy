"""测试运行器 + 错误日志生成。

运行pytest，失败时自动写入 logs/error.json 供AI读取修复。

用法：
    python scripts/run_tests.py              # 运行全部测试
    python scripts/run_tests.py --fix        # 运行并尝试自主修复
    python scripts/run_tests.py --check-keywords  # 只校验关键词
    python scripts/run_tests.py --check-nav-manifest  # 只校验 NAV manifest
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

LOGS_DIR = _ROOT / "logs"
ERROR_FILE = LOGS_DIR / "error.json"


def run_pytest(test_path: str = "tests/") -> dict:
    """运行pytest，返回结果摘要。"""
    result = subprocess.run(
        [sys.executable, "-m", "pytest", test_path, "-v", "--tb=short", "--no-header"],
        capture_output=True, text=True, cwd=str(_ROOT),
        timeout=120,
    )

    output = result.stdout + result.stderr

    # 解析结果
    passed = output.count(" PASSED")
    failed = output.count(" FAILED")
    errors = output.count(" ERROR")
    total = passed + failed + errors

    # 提取失败详情
    failures = []
    lines = output.split("\n")
    for i, line in enumerate(lines):
        if " FAILED" in line:
            test_name = line.split(" FAILED")[0].strip().split("::")[-1]
            # 找错误详情（下一段缩进内容）
            detail_lines = []
            for j in range(i + 1, min(i + 10, len(lines))):
                if lines[j].startswith(" ") or lines[j].startswith("E "):
                    detail_lines.append(lines[j].strip())
                elif lines[j].strip() and not lines[j].startswith("-"):
                    break
            failures.append({
                "test": test_name,
                "detail": "\n".join(detail_lines[:5]),
            })

    return {
        "timestamp": datetime.now().isoformat(),
        "total": total,
        "passed": passed,
        "failed": failed,
        "errors": errors,
        "success": result.returncode == 0,
        "output": output[-2000:] if len(output) > 2000 else output,  # 截断
        "failures": failures,
        "returncode": result.returncode,
    }


def save_error_log(result: dict) -> None:
    """保存错误日志到 logs/error.json。"""
    LOGS_DIR.mkdir(exist_ok=True)
    ERROR_FILE.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


def check_keywords_schema() -> dict:
    """单独校验关键词schema。"""
    from core.schemas import validate_keywords_file
    kw_path = _ROOT / "config" / "signal_keywords.json"
    ok, msgs = validate_keywords_file(kw_path)
    return {
        "timestamp": datetime.now().isoformat(),
        "check": "keywords_schema",
        "success": ok,
        "messages": msgs,
    }


def check_policy_output() -> dict:
    """校验最新政策输出。"""
    from core.schemas import validate_policy_file
    policy_dir = _ROOT / "data" / "policy"
    files = [f for f in policy_dir.glob("*.json") if f.name != "dynamic_pool.json"]
    if not files:
        return {"timestamp": datetime.now().isoformat(), "check": "policy_output", "success": True, "messages": ["无policy文件"]}

    latest = sorted(files)[-1]
    ok, msgs = validate_policy_file(latest)
    return {
        "timestamp": datetime.now().isoformat(),
        "check": "policy_output",
        "file": str(latest.name),
        "success": ok,
        "messages": msgs,
    }


def check_nav_manifest() -> dict:
    """校验 pilot NAV manifest。"""
    result = subprocess.run(
        ["python", "scripts\\build_nav_manifest.py", "--check"],
        capture_output=True, text=True, cwd=str(_ROOT),
        timeout=60,
    )
    output = result.stdout + result.stderr
    return {
        "timestamp": datetime.now().isoformat(),
        "check": "nav_manifest",
        "success": result.returncode == 0,
        "returncode": result.returncode,
        "output": output.strip(),
    }


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--fix", action="store_true", help="失败时尝试自主修复")
    parser.add_argument("--check-keywords", action="store_true", help="只校验关键词")
    parser.add_argument("--check-policy", action="store_true", help="只校验政策输出")
    parser.add_argument("--check-nav-manifest", action="store_true", help="只校验 NAV manifest")
    parser.add_argument("--test-path", default="tests/", help="测试路径")
    args = parser.parse_args()

    if args.check_keywords:
        r = check_keywords_schema()
        print(f"关键词校验: {'PASS' if r['success'] else 'FAIL'}")
        for m in r["messages"]:
            print(f"  {m}")
        if not r["success"]:
            save_error_log(r)
            sys.exit(1)
        return

    if args.check_policy:
        r = check_policy_output()
        print(f"政策输出校验: {'PASS' if r['success'] else 'FAIL'}")
        for m in r["messages"]:
            print(f"  {m}")
        if not r["success"]:
            save_error_log(r)
            sys.exit(1)
        return

    if args.check_nav_manifest:
        r = check_nav_manifest()
        print(f"NAV manifest校验: {'PASS' if r['success'] else 'FAIL'}")
        if r["output"]:
            print(r["output"])
        if not r["success"]:
            save_error_log(r)
            sys.exit(1)
        return

    # 运行测试
    print("运行pytest...")
    result = run_pytest(args.test_path)

    print(f"\n结果: {result['passed']} passed, {result['failed']} failed, {result['errors']} errors")

    if result["success"]:
        print("ALL TESTS PASSED")
        # 清除旧错误日志
        if ERROR_FILE.exists():
            ERROR_FILE.unlink()
    else:
        print("TESTS FAILED")
        save_error_log(result)
        print(f"错误日志已保存: {ERROR_FILE}")

        if result["failures"]:
            print("\n失败详情:")
            for f in result["failures"]:
                print(f"  - {f['test']}: {f['detail'][:80]}")

        if args.fix:
            print("\n自主修复模式：读取 error.json...")
            print(f"  AI应读取 {ERROR_FILE} 并修复以下问题:")
            for f in result["failures"]:
                print(f"  - {f['test']}")

        sys.exit(1)


if __name__ == "__main__":
    main()
