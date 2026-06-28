"""扫描所有已安装数据接口库，生成目录并与项目已用接口对比。

覆盖: akshare, tushare, baostock, ccxt, yfinance, openbb, pandas-datareader

用法:
    python scripts/sync_data_apis.py           # 全量扫描
    python scripts/sync_data_apis.py --unused   # 只输出未用接口
"""

from __future__ import annotations

import importlib
import inspect
import re
import sys
from datetime import date
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR

CATALOG_DIR = DATA_DIR / "docs"

# ── 库定义 ──────────────────────────────────────────────────────────────────

LIBRARIES = [
    {
        "name": "akshare",
        "import_as": "ak",
        "module": "akshare",
        "scan_module": "akshare",
        "desc": "东方财富/新浪/巨潮等A股数据聚合",
    },
    {
        "name": "tushare",
        "import_as": ["ts", "tushare"],
        "module": "tushare",
        "scan_module": "tushare",
        "desc": "Tushare Pro 数据接口（需token）",
    },
    {
        "name": "baostock",
        "import_as": "bs",
        "module": "baostock",
        "scan_module": "baostock",
        "desc": "证券宝 - 免费A股历史数据",
    },
    {
        "name": "yfinance",
        "import_as": "yf",
        "module": "yfinance",
        "scan_module": "yfinance",
        "desc": "Yahoo Finance 全球市场数据",
    },
    {
        "name": "ccxt",
        "import_as": "ccxt",
        "module": "ccxt",
        "scan_module": "ccxt",
        "desc": "加密货币交易所统一接口",
    },
    {
        "name": "pandas_datareader",
        "import_as": ["pdr", "web"],
        "module": "pandas_datareader",
        "scan_module": "pandas_datareader",
        "desc": "Pandas 数据读取器（FRED/Stooq等）",
    },
]


def _scan_used_functions(lib_def: dict) -> set[str]:
    """扫描项目代码中实际调用的库函数。"""
    used: set[str] = set()
    aliases = lib_def["import_as"]
    if isinstance(aliases, str):
        aliases = [aliases]

    # 匹配 pattern: alias.func_name( 或 alias.func_name,
    pats = []
    for alias in aliases:
        escaped = re.escape(alias)
        pats.append(re.compile(rf'{escaped}\.(\w+)\s*[\(\,]'))
        # 也匹配 from module import func 的用法
        pats.append(re.compile(rf'from\s+{escaped}\s+import\s+(\w+)'))

    for py_file in _ROOT.rglob("*.py"):
        if "site-packages" in str(py_file) or "__pycache__" in str(py_file):
            continue
        try:
            text = py_file.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for pat in pats:
            for match in pat.finditer(text):
                used.add(match.group(1))
    return used


def _get_public_functions(module_name: str) -> list[tuple[str, str, str]]:
    """获取模块的公开函数列表。"""
    try:
        mod = importlib.import_module(module_name)
    except Exception as e:
        return []

    result = []
    for name, obj in sorted(vars(mod).items()):
        if name.startswith("_"):
            continue
        # 只要函数和类（跳过模块导入）
        if not (inspect.isfunction(obj) or inspect.ismethod(obj)):
            # 对 ccxt 特殊处理：类也是接口
            if module_name == "ccxt" and inspect.isclass(obj):
                pass
            elif module_name != "ccxt":
                continue
        doc = (getattr(obj, "__doc__", "") or "").strip().split("\n")[0][:120]
        try:
            sig = str(inspect.signature(obj))[:80]
        except (ValueError, TypeError):
            sig = ""
        result.append((name, doc, sig))
    return result


def _get_openbb_functions() -> list[tuple[str, str, str]]:
    """特殊处理 OpenBB：扫描 ProviderRegistry 的命令。"""
    try:
        from openbb_core.app.provider_interface import ProviderInterface
        pi = ProviderInterface()
        commands = []
        for cmd_name in sorted(dir(pi)):
            if cmd_name.startswith("_"):
                continue
            obj = getattr(pi, cmd_name, None)
            if callable(obj):
                doc = (getattr(obj, "__doc__", "") or "").strip().split("\n")[0][:120]
                commands.append((cmd_name, doc, ""))
        return commands
    except Exception:
        pass

    # 备用：扫描 openbb 包的 __all__
    try:
        import openbb
        result = []
        for name in sorted(getattr(openbb, "__all__", [])):
            obj = getattr(openbb, name, None)
            doc = (getattr(obj, "__doc__", "") or "").strip().split("\n")[0][:80] if obj else ""
            result.append((name, doc, ""))
        return result
    except Exception:
        return []


def _classify(name: str) -> str:
    parts = name.split("_")
    return parts[0] if len(parts) >= 2 else "other"


def _find_relevant_funcs(all_funcs: list[tuple[str, str, str]], keywords: list[str]) -> list[tuple[str, str, str]]:
    """按关键词过滤金融相关函数。"""
    return [(n, d, s) for n, d, s in all_funcs
            if any(k in n.lower() for k in keywords)
            or any(k in d.lower() for k in keywords)]


# ── 金融相关关键词 ──────────────────────────────────────────────────────────

FINANCE_KEYWORDS = [
    "fund", "stock", "bond", "etf", "index", "macro", "gdp", "cpi",
    "rate", "forex", "currency", "commodity", "gold", "oil", "futures",
    "option", "crypto", "market", "trade", "portfolio", "nav",
    "dividend", "earnings", "pe", "pb", "roe", "eps", "sector",
    "industry", "holding", "manager", "rating", "risk", "sharpe",
    "drawdown", "volatility", "aum", "scale", "flow",
]


def scan_library(lib_def: dict) -> dict:
    """扫描单个库，返回结果字典。"""
    name = lib_def["name"]
    module_name = lib_def["scan_module"]

    print(f"  扫描 {name}...", end=" ", flush=True)

    if name == "openbb":
        all_funcs = _get_openbb_functions()
    else:
        all_funcs = _get_public_functions(module_name)

    used = _scan_used_functions(lib_def)

    # 过滤金融相关
    relevant = _find_relevant_funcs(all_funcs, FINANCE_KEYWORDS)
    unused_relevant = [(n, d, s) for n, d, s in relevant if n not in used]

    print(f"{len(all_funcs)} 个函数, {len(relevant)} 个金融相关, 已用 {len(used)} 个")

    return {
        "name": name,
        "desc": lib_def["desc"],
        "all_funcs": all_funcs,
        "relevant": relevant,
        "used": used,
        "unused_relevant": unused_relevant,
    }


def generate_all_catalogs() -> None:
    """扫描所有库并生成报告。"""
    CATALOG_DIR.mkdir(parents=True, exist_ok=True)

    print("=" * 60)
    print("数据接口全量扫描")
    print("=" * 60)

    results = []
    for lib_def in LIBRARIES:
        try:
            r = scan_library(lib_def)
            results.append(r)
        except Exception as e:
            print(f"  [ERROR] {lib_def['name']}: {e}")

    # 写综合报告
    report_path = CATALOG_DIR / "data_apis_report.txt"
    with report_path.open("w", encoding="utf-8") as f:
        f.write(f"数据接口全量扫描报告\n")
        f.write(f"生成日期: {date.today().isoformat()}\n")
        f.write("=" * 80 + "\n\n")

        # 汇总表
        f.write("【汇总】\n")
        f.write(f"{'库名':<25} {'总函数':>8} {'金融相关':>8} {'已用':>8} {'未用':>8}\n")
        f.write("-" * 60 + "\n")
        total_all = total_rel = total_used = total_unused = 0
        for r in results:
            n_all = len(r["all_funcs"])
            n_rel = len(r["relevant"])
            n_used = len(r["used"])
            n_unused = len(r["unused_relevant"])
            total_all += n_all
            total_rel += n_rel
            total_used += n_used
            total_unused += n_unused
            f.write(f"{r['name']:<25} {n_all:>8} {n_rel:>8} {n_used:>8} {n_unused:>8}\n")
        f.write("-" * 60 + "\n")
        f.write(f"{'合计':<25} {total_all:>8} {total_rel:>8} {total_used:>8} {total_unused:>8}\n")

        # 各库详情
        for r in results:
            f.write(f"\n{'='*80}\n")
            f.write(f"【{r['name']}】{r['desc']}\n")
            f.write(f"{'='*80}\n\n")

            # 已用
            if r["used"]:
                f.write(f"  已用接口 ({len(r['used'])}个):\n")
                for n in sorted(r["used"]):
                    f.write(f"    ✓ {n}\n")
                f.write("\n")

            # 未用金融相关
            if r["unused_relevant"]:
                f.write(f"  未用金融相关 ({len(r['unused_relevant'])}个):\n")
                for n, d, s in r["unused_relevant"]:
                    f.write(f"    ✗ {n}{s}\n")
                    if d:
                        f.write(f"      {d}\n")
                f.write("\n")

    # 写未用接口清单（简洁版，供快速浏览）
    unused_path = CATALOG_DIR / "data_apis_unused.txt"
    with unused_path.open("w", encoding="utf-8") as f:
        f.write(f"未使用的金融数据接口 (按库分组)\n")
        f.write(f"生成日期: {date.today().isoformat()}\n")
        f.write("=" * 80 + "\n")
        for r in results:
            if not r["unused_relevant"]:
                continue
            f.write(f"\n--- {r['name']} ({len(r['unused_relevant'])}个未用) ---\n")
            for n, d, s in r["unused_relevant"]:
                f.write(f"  {n}{s}\n")
                if d:
                    f.write(f"    {d}\n")

    # 打印摘要
    print(f"\n{'='*60}")
    print(f"扫描完成:")
    print(f"  综合报告: {report_path}")
    print(f"  未用清单: {unused_path}")
    print(f"\n  {'库名':<20} {'总函数':>6} {'金融':>6} {'已用':>6} {'未用':>6}")
    print(f"  {'-'*50}")
    for r in results:
        print(f"  {r['name']:<20} {len(r['all_funcs']):>6} "
              f"{len(r['relevant']):>6} {len(r['used']):>6} {len(r['unused_relevant']):>6}")


if __name__ == "__main__":
    generate_all_catalogs()
