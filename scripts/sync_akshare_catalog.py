"""扫描 AKShare 全量接口，生成目录并与已用接口对比。

用法:
    python scripts/sync_akshare_catalog.py           # 生成目录 + 差异报告
    python scripts/sync_akshare_catalog.py --diff-only  # 只输出未用接口
"""

from __future__ import annotations

import inspect
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR

CATALOG_PATH = DATA_DIR / "docs" / "akshare_catalog.txt"
DIFF_PATH = DATA_DIR / "docs" / "akshare_unused_fund_apis.txt"

# 项目中已用的 AKShare 函数（从 grep 结果自动收集）
def _scan_used_functions() -> set[str]:
    """扫描项目代码中实际调用的 ak.* 函数名。"""
    used: set[str] = set()
    patterns = [
        re.compile(r'ak\.(\w+)\s*\('),
        re.compile(r'ak\.(\w+)\s*,'),
    ]
    for py_file in _ROOT.rglob("*.py"):
        # 跳过 site-packages 和 __pycache__
        if "site-packages" in str(py_file) or "__pycache__" in str(py_file):
            continue
        try:
            text = py_file.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for pat in patterns:
            for match in pat.finditer(text):
                used.add(match.group(1))
    return used


def _get_all_functions() -> list[tuple[str, str, str]]:
    """返回 [(name, doc_first_line, signature)] 列表。"""
    import akshare as ak
    result = []
    for name, obj in sorted(vars(ak).items()):
        if name.startswith("_") or not callable(obj):
            continue
        if not inspect.isfunction(obj):
            continue
        doc = (getattr(obj, "__doc__", "") or "").strip().split("\n")[0][:120]
        try:
            sig = str(inspect.signature(obj))[:80]
        except (ValueError, TypeError):
            sig = ""
        result.append((name, doc, sig))
    return result


def _classify(name: str) -> str:
    """按前缀分领域。"""
    parts = name.split("_")
    if len(parts) >= 2:
        return parts[0]
    return "other"


def generate_catalog() -> None:
    """生成全量目录 + 未用基金接口报告。"""
    CATALOG_PATH.parent.mkdir(parents=True, exist_ok=True)

    all_funcs = _get_all_functions()
    used = _scan_used_functions()

    # 按领域分组
    groups: dict[str, list[tuple[str, str, str]]] = {}
    for name, doc, sig in all_funcs:
        groups.setdefault(_classify(name), []).append((name, doc, sig))

    # 写全量目录
    with CATALOG_PATH.open("w", encoding="utf-8") as f:
        f.write(f"AKShare 接口目录 (共{len(all_funcs)}个, 已用{len(used)}个)\n")
        f.write(f"生成日期: {date.today().isoformat()}\n")
        f.write("=" * 80 + "\n\n")

        for key in sorted(groups):
            items = groups[key]
            f.write(f"--- {key} ({len(items)}个) ---\n")
            for name, doc, sig in items:
                marker = " [已用]" if name in used else ""
                f.write(f"  {name}{sig}{marker}\n")
                if doc:
                    f.write(f"    {doc}\n")
            f.write("\n")

    # 写基金未用接口报告
    fund_funcs = [(n, d, s) for n, d, s in all_funcs if "fund" in n.lower()]
    unused_fund = [(n, d, s) for n, d, s in fund_funcs if n not in used]

    with DIFF_PATH.open("w", encoding="utf-8") as f:
        f.write(f"AKShare 基金接口 - 未使用清单 (共{len(unused_fund)}个)\n")
        f.write(f"生成日期: {date.today().isoformat()}\n")
        f.write("=" * 80 + "\n\n")

        # 按潜在价值分组
        high_value = []
        medium_value = []
        low_value = []

        for name, doc, sig in unused_fund:
            # 高价值：评级、风险、经理、规模、持仓变动
            if any(k in name for k in ("rating", "analysis", "achievement",
                                        "scale_change", "hold_structure",
                                        "profit_probability", "overview",
                                        "fee", "aum", "portfolio_change",
                                        "portfolio_bond", "report_stock")):
                high_value.append((name, doc, sig))
            # 中等：各种排行、ETF、LOF
            elif any(k in name for k in ("rank", "etf", "lof", "money",
                                          "graded", "financial", "hk",
                                          "new_found", "announcement",
                                          "report_")):
                medium_value.append((name, doc, sig))
            else:
                low_value.append((name, doc, sig))

        def _write_section(title: str, items: list) -> None:
            if not items:
                return
            f.write(f"\n{'='*60}\n")
            f.write(f"{title} ({len(items)}个)\n")
            f.write(f"{'='*60}\n\n")
            for name, doc, sig in items:
                f.write(f"  {name}{sig}\n")
                if doc:
                    f.write(f"    {doc}\n")

        _write_section("★★★ 高价值 - 建议接入", high_value)
        _write_section("★★ 中等 - 按需接入", medium_value)
        _write_section("★ 低优先", low_value)

    # 打印摘要
    print(f"全量目录: {CATALOG_PATH} ({len(all_funcs)} 个接口)")
    print(f"未用基金接口: {DIFF_PATH} ({len(unused_fund)} 个)")
    print(f"  高价值: {len(high_value)} 个")
    print(f"  中等: {len(medium_value)} 个")
    print(f"  低优先: {len(low_value)} 个")
    print(f"\n已用接口: {sorted(used)}")

    # 保存快照供下次对比，然后检查新增接口
    prev_path = DATA_DIR / "docs" / "akshare_catalog_prev.txt"
    if CATALOG_PATH.exists() and not prev_path.exists():
        import shutil
        shutil.copy2(CATALOG_PATH, prev_path)
    if prev_path.exists():
        prev_names = set()
        for line in prev_path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s{2}(\w+)\(", line)
            if m:
                prev_names.add(m.group(1))
        curr_names = {n for n, _, _ in all_funcs}
        new_apis = curr_names - prev_names
        removed = prev_names - curr_names
        if new_apis:
            print(f"\n🆕 新增接口 ({len(new_apis)}个):")
            for api in sorted(new_apis):
                print(f"  + {api}")
        if removed:
            print(f"\n❌ 移除接口 ({len(removed)}个):")
            for api in sorted(removed):
                print(f"  - {api}")
    else:
        print(f"\n(首次运行，下次可对比新增接口)")

    # 更新快照（在 diff 之后）
    import shutil
    shutil.copy2(CATALOG_PATH, prev_path)


if __name__ == "__main__":
    generate_catalog()
