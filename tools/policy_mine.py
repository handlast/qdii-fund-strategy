"""政策真伪信号：本地LLM批量分析。

架构：
  1. 数据来源：从 news/raw/ 读取已拉取的CCTV+CLS数据（不再重复拉取）
  2. LLM批量分析：本地gemma4一次性判断所有条目（真伪+行业+力度）
  3. 输出：factor/daily/ (日频), factor/weekly/ (周频), factor/monthly/ (月频)

用法：
    python tools/news_fetch.py daily        # 先跑：统一拉取，按信号类型分四类
    python tools/policy_mine.py              # 再跑：从news/raw读取+LLM分析
    python tools/policy_mine.py --weekly     # 生成周度因子
    python tools/policy_mine.py --monthly    # 生成月度因子
"""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import date, datetime
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.schemas import DailyAggregate, NewsItem

NEWS_DIR = DATA_DIR / "news"
DAILY_DIR = NEWS_DIR / "daily"
RAW_NEWS_DIR = DATA_DIR / "news" / "raw"
FACTOR_DIR = DATA_DIR / "factor"
DAILY_FACTOR_DIR = FACTOR_DIR / "daily"
WEEKLY_FACTOR_DIR = FACTOR_DIR / "weekly"
MONTHLY_FACTOR_DIR = FACTOR_DIR / "monthly"
MONTHLY_POLICY_FILE = MONTHLY_FACTOR_DIR / "policy_factors_monthly.csv"

# Legacy aliases for backward compatibility
POLICY_DIR = DAILY_FACTOR_DIR
SIGNAL_POLICY_DIR = RAW_NEWS_DIR
WEEKLY_POLICY_DIR = WEEKLY_FACTOR_DIR

# 申万一级行业（31个）
STANDARD_SECTORS = (
    "农林牧渔", "基础化工", "钢铁", "有色金属", "电子", "汽车", "家用电器",
    "食品饮料", "纺织服饰", "轻工制造", "医药生物", "公用事业", "交通运输",
    "房地产", "商贸零售", "社会服务", "银行", "非银金融", "综合",
    "建筑材料", "建筑装饰", "电力设备", "机械设备", "国防军工", "计算机",
    "传媒", "通信", "煤炭", "石油石化", "环保", "美容护理",
)


# ══════════════════════════════════════════════════════════════════════════════
# 宏观上下文
# ══════════════════════════════════════════════════════════════════════════════


def _get_latest_yoy(df: pd.DataFrame, yoy_col_idx: int = 2) -> tuple[float, str] | None:
    """从DataFrame中取最新的同比增长率。返回 (值, 月份字符串) 或 None。"""
    if df is None or df.empty:
        return None
    if yoy_col_idx >= len(df.columns):
        return None
    col0 = df.iloc[:, 0].astype(str)
    rows = []
    for i in range(len(df)):
        m = re.search(r'(\d{4})', col0.iloc[i])
        if m:
            yr = int(m.group(1))
            mm = re.search(r'(\d{2})月', col0.iloc[i])
            mo = int(mm.group(1)) if mm else 0
            rows.append((yr, mo, i))
    if not rows:
        return None
    rows.sort(key=lambda x: (x[0], x[1]), reverse=True)
    for yr, mo, idx in rows:
        try:
            val = float(df.iloc[idx, yoy_col_idx])
        except (ValueError, TypeError):
            continue
        if np.isfinite(val):
            return val, str(col0.iloc[idx])
    return None


def fetch_macro_context() -> str:
    """拉取宏观数据作为LLM上下文。返回一句话摘要。"""
    import akshare as ak
    parts = []

    try:
        df = ak.macro_china_czsr()
        result = _get_latest_yoy(df, 2)
        if result is not None:
            yoy, period = result
            parts.append(f"财政收入同比{yoy:+.1f}%({period})")
    except Exception:
        pass

    try:
        df = ak.macro_china_lpr()
        if df is not None and len(df) >= 1:
            col0 = df.iloc[:, 0].astype(str)
            best_idx = 0
            best_date = ""
            for i in range(len(df)):
                s = col0.iloc[i]
                if s > best_date:
                    best_date = s
                    best_idx = i
            if "LPR1Y" in df.columns:
                cur_val = df.iloc[best_idx]["LPR1Y"]
                cur = float(cur_val) if pd.notna(cur_val) and np.isfinite(float(cur_val)) else None
                if cur is not None:
                    parts.append(f"LPR {cur:.2f}%")
    except Exception:
        pass

    try:
        df = ak.macro_china_new_financial_credit()
        result = _get_latest_yoy(df, 2)
        if result is not None:
            yoy, period = result
            parts.append(f"信贷同比{yoy:+.1f}%({period})")
    except Exception:
        pass

    try:
        df = ak.macro_china_money_supply()
        result = _get_latest_yoy(df, 2)
        if result is not None:
            yoy, period = result
            parts.append(f"M2同比{yoy:+.1f}%({period})")
    except Exception:
        pass

    return "，".join(parts) if parts else "无宏观数据"


# ══════════════════════════════════════════════════════════════════════════════
# 数据采集（从 news/raw/ 读取，不再重复拉取）
# ══════════════════════════════════════════════════════════════════════════════


def fetch_policy_items(target_date: date | None = None) -> list[dict]:
    """从 news/raw/ 读取已拉取的政策数据。"""
    if target_date is None:
        target_date = date.today()
    path = SIGNAL_POLICY_DIR / f"{target_date.isoformat()}.json"
    if not path.exists():
        log.warning("%s 不存在，请先运行 news_fetch.py daily", path.name)
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("items", [])


# ── 研报聚合信号 ─────────────────────────────────────────────────────────────

REPORT_POLICY_DISCOUNT = 0.3


def fetch_report_policy_signals(target_date: date | None = None) -> list[dict]:
    """从研报因子缓存提取聚合信号。返回一条聚合记录。"""
    signal_cache = _ROOT / "data" / "reports" / "stock_signals.csv"
    if not signal_cache.exists():
        return []

    df = pd.read_csv(signal_cache, dtype={"code": str})
    if df.empty:
        return []

    total_reports = 0
    total_recent_30d = 0
    total_eps_up = 0
    total_signal = 0.0
    count_with_signal = 0

    for _, row in df.iterrows():
        recent_30d = float(row.get("recent_30d", 0) or 0)
        avg_signal = float(row.get("avg_signal", 0) or 0)
        eps_revision = float(row.get("eps_revision_pct", 0) or 0)
        report_count = int(row.get("report_count", 0) or 0)

        total_reports += report_count
        total_recent_30d += recent_30d
        if eps_revision > 0:
            total_eps_up += 1
        if avg_signal > 0:
            total_signal += avg_signal
            count_with_signal += 1

    if total_recent_30d <= 0:
        return []

    avg_signal_all = total_signal / count_with_signal if count_with_signal > 0 else 0
    eps_up_ratio = total_eps_up / len(df) if len(df) > 0 else 0

    raw_score = total_recent_30d * max(avg_signal_all, 0.1) * 0.3
    if eps_up_ratio > 0.3:
        raw_score += 1.0

    discounted_score = round(raw_score * REPORT_POLICY_DISCOUNT, 2)

    if discounted_score <= 0:
        return []

    return [{
        "source": "研报聚合",
        "title": f"全市场研报热度: {total_recent_30d}篇/30天, 平均信号{avg_signal_all:.2f}, EPS上调{eps_up_ratio:.0%}",
        "content": "",
        "classification": "confirmed_real",
        "adjusted_score": min(discounted_score, 10.0),
        "sectors": [],
        "classify_reason": f"研报聚合信号: {total_recent_30d}篇/30天, EPS上调{eps_up_ratio:.0%}",
        "report_total": total_reports,
        "report_recent_30d": total_recent_30d,
        "report_avg_signal": round(avg_signal_all, 2),
        "report_eps_up_ratio": round(eps_up_ratio, 2),
    }]


# ══════════════════════════════════════════════════════════════════════════════
# LLM批量分析
# ══════════════════════════════════════════════════════════════════════════════

_BATCH_SIZE = 15  # 每批最多条目数（防输出截断）

_SYSTEM_PROMPT = """你是A股政策分析师。判断每条新闻是否为真政策信号。

真政策（is_real=true）= 满足以下任一：
1. 政府资金落地：财政补贴拨款、超长期特别国债、专项资金、转移支付、农业保险赔付
2. 税收优惠：增值税减免、所得税优惠、留抵退税
3. 政府融资：专项债/国债/地方债/主权债券发行
4. 国资操作：汇金增持、社保基金、央企重组、国资入场
5. 正式文件：国务院/部委审议通过、印发、部署、通知
6. 央行操作：降准、降息、MLF、逆回购、结构性货币政策
7. 政策效果报道：明确提到政府已出台的政策正在落地执行（如"多地优化公积金政策""消费补贴效果显现"），score减半
8. 地方政策：省级以上政府出台的具体措施（如"某省发布XX实施方案"）

假政策（is_real=false）：
- 纯情绪词/市场预测/分析师观点/传闻/"有望""或将"
- 外国政策（美联储/日本央行/欧洲央行等），A股投资者不直接关心
- 党建宣传、人事选举、文化活动
- 纯经济数据统计（不涉及新政策）

政策措辞定性规则（关键！直接影响score和方向判断）：
- "鼓励""引导""支持"：必须查有无配套补贴/专项资金/税收减免。有资金落地→正常评分；无资金→观望信号，score≤2，reason标注"无实质资金"
- "重点培育""大力发展""战略性新兴产业"：看有无低息贷款/产业基金/专项扶持。有→可以慢慢布局，score 5-7；无→仅方向性表态，score≤3
- "规范""提质升级""专项整治""有序清理""淘汰落后产能"：利空信号，is_real仍可为true但score必须标注direction="negative"，该行业应及时退场
- "扩大内需""促进消费"：看具体措施。有消费券/补贴→score高；仅方向性→score低

输出纯JSON数组，不要任何解释文字。"""

_USER_TEMPLATE = """宏观环境: {macro}

逐条分析，输出JSON数组，每条字段:
- index: 序号
- is_real: true/false
- score: 0-10(10=真金白银落地, 7=正式文件/操作, 5=政策效果报道/地方政策, 0=纯口号)
- direction: "positive"/"negative"/"neutral"（规范/清理/整治→negative）
- sectors: 受影响行业数组(从{sectors}中选，可多选，无则[])
- reason: 一句话理由（必须标注有无实质资金）

行业归属规则:
- 房地产/住建/公积金/保障房→房地产, 建筑装饰, 建筑材料
- 银行/保险/券商/基金→银行, 非银金融
- 政府融资/主权债/国债/专项债发行→银行, 非银金融（债券承销、流动性受益）
- 钢铁/有色/煤炭/化工/建材/航运→钢铁, 有色金属, 煤炭, 基础化工, 建筑材料, 交通运输
- 半导体/芯片/AI/软件/互联网→电子, 计算机, 通信, 传媒
- 光伏/锂电/储能/风电→电力设备
- 汽车/新能源车→汽车
- 家电/消费电子→家用电器
- 白酒/食品/零售→食品饮料, 商贸零售
- 医药/生物/创新药→医药生物
- 军工/航天/导弹→国防军工
- 涉及多个行业时必须全部列出，不要只选一个

评分标准:
- 10分: 中央财政直接拨款/超长期特别国债/降准降息（新增流动性）
- 8-9分: 新增专项债额度/新增国债发行/央企增持（新增资金入场）
- 6-7分: 再融资/展期/借新还旧（存量资金操作，非新增刺激）；国务院文件/部委政策（有配套资金）
- 5分: 政策效果报道/地方政策/公积金优化（已有政策扩散）
- 2-4分: "鼓励引导"类（有资金）/ "重点培育"类（有低息贷款）
- 1分: 仅方向性表态，无资金落地
- 0分: 喊口号/外国/无关
- 负分: 规范/整治/清理类（利空）

政府融资细分（重要！）:
- 主权债券发行/借新还旧/债务展期 → 6-7分（再融资，非新增刺激）
- 新增专项债额度/新增国债规模 → 8-9分（新增资金）
- 降准/降息/MLF投放 → 10分（直接释放流动性）

新闻:
{items}"""


def llm_analyze_policy_batch(items: list[dict], macro_context: str = "") -> list[dict]:
    """本地LLM批量分析政策新闻。

    输入: 原始条目列表 [{"source", "title", "content"}, ...]
    输出: 每条增加 classification, adjusted_score, sectors, classify_reason
    """
    from core.llm_provider import chat as llm_chat

    if not items:
        return []

    sectors_str = "/".join(STANDARD_SECTORS)
    all_results: list[dict] = []
    llm_calls = 0

    # 分批处理
    for batch_start in range(0, len(items), _BATCH_SIZE):
        batch = items[batch_start:batch_start + _BATCH_SIZE]

        # 构建prompt
        items_text = ""
        for i, it in enumerate(batch):
            idx = batch_start + i + 1
            title = it.get("title", "")
            content = it.get("content", "")
            items_text += f"{idx}. {title}\n"
            if content and content != title:
                items_text += f"   {content[:200]}\n"
            items_text += "\n"

        user = _USER_TEMPLATE.format(
            macro=macro_context,
            sectors=sectors_str,
            items=items_text.strip(),
        )

        try:
            resp = llm_chat(
                system=_SYSTEM_PROMPT,
                user=user,
                temperature=0.05,
                top_p=0.1,
                top_k=1,
            )
            llm_calls += 1

            # 解析JSON
            parsed = _parse_llm_response(resp, len(batch))

            for i, it in enumerate(batch):
                result = parsed[i] if i < len(parsed) else {}
                is_real = result.get("is_real", False)
                score = float(result.get("score", 0))
                direction = result.get("direction", "positive")
                sectors = result.get("sectors", [])
                reason = result.get("reason", "")

                # 确保sectors是列表且只含标准行业
                if isinstance(sectors, str):
                    sectors = [sectors]
                sectors = [s for s in sectors if s in STANDARD_SECTORS]

                it["classification"] = "confirmed_real" if is_real else "confirmed_fake"
                it["adjusted_score"] = min(max(score, -10), 10)
                it["direction"] = direction
                it["sectors"] = sectors
                it["classify_reason"] = reason

                all_results.append(it)

        except Exception as e:
            log.warning("LLM批次%d失败: %s", batch_start // _BATCH_SIZE + 1, e)
            # 失败时标记为fake
            for it in batch:
                it["classification"] = "confirmed_fake"
                it["adjusted_score"] = 0
                it["sectors"] = []
                it["classify_reason"] = f"LLM失败: {e}"
                all_results.append(it)

    return all_results


# ── 多数票稳定化 ───────────────────────────────────────────────────────────────

_VOTE_COUNT = 1  # 跑几次取多数


def llm_analyze_with_votes(items: list[dict], macro_context: str = "") -> list[dict]:
    """LLM-1 + LLM-X 跑多次取多数票，消除随机性。"""
    if not items:
        return []

    # 收集每次投票: {title: [(classification, score, direction, reason), ...]}
    from copy import deepcopy
    votes: dict[str, list[tuple[str, float, str, str]]] = {it["title"]: [] for it in items}

    for round_i in range(_VOTE_COUNT):
        batch = deepcopy(items)
        analyzed = llm_analyze_policy_batch(batch, macro_context)
        analyzed = llm_cross_validate(analyzed)
        for it in analyzed:
            title = it["title"]
            cls = it.get("classification", "confirmed_fake")
            score = it.get("adjusted_score", 0)
            direction = it.get("direction", "neutral")
            reason = it.get("classify_reason", "")
            votes[title].append((cls, score, direction, reason))

    # 多数票
    for it in items:
        title = it["title"]
        round_votes = votes[title]

        # 分类多数票
        cls_counts: dict[str, int] = {}
        for cls, _, _, _ in round_votes:
            cls_counts[cls] = cls_counts.get(cls, 0) + 1
        majority_cls = max(cls_counts, key=cls_counts.get)

        # 对于多数票是real的，取中位数分数
        real_scores = [s for c, s, _, _ in round_votes if c == "confirmed_real"]
        real_directions = [d for c, _, d, _ in round_votes if c == "confirmed_real"]
        real_reasons = [r for c, _, _, r in round_votes if c == "confirmed_real"]

        if majority_cls == "confirmed_real" and real_scores:
            median_score = sorted(real_scores)[len(real_scores) // 2]
            # 方向多数票
            dir_counts: dict[str, int] = {}
            for d in real_directions:
                dir_counts[d] = dir_counts.get(d, 0) + 1
            majority_dir = max(dir_counts, key=dir_counts.get)
            it["classification"] = "confirmed_real"
            it["adjusted_score"] = median_score
            it["direction"] = majority_dir
            it["classify_reason"] = real_reasons[0] if real_reasons else ""
        else:
            it["classification"] = majority_cls
            it["adjusted_score"] = 0
            it["direction"] = "neutral"
            it["classify_reason"] = f"多数票({_VOTE_COUNT}轮): {cls_counts}"

        # 投票详情
        it["_vote_detail"] = {
            "rounds": _VOTE_COUNT,
            "votes": [(c, s, d) for c, s, d, _ in round_votes],
            "majority": majority_cls,
        }

    real_after = sum(1 for it in items if it["classification"] == "confirmed_real")
    log.info(f"  [投票] {_VOTE_COUNT}轮多数票 → {real_after}条真政策")
    return items


# ── 交叉验证：对抗性挑战真政策 ─────────────────────────────────────────────────

_CROSSVAL_SYSTEM = """你是严格的政策审计员。有人把以下新闻判定为"真政策"，你的任务是**尝试推翻**每条判断。

对每条，问自己：
1. 这是新政策宣布，还是旧闻重提/效果描述？
2. 有具体财政/行政措施，还是只有方向性表述？
3. 来源是官方文件，还是媒体解读/分析师观点？

如果你能推翻，verdict="reject"，reason说明理由。
如果你推翻不了，verdict="keep"，reason说明为何无法推翻。

输出纯JSON数组，不要解释文字。"""

_CROSSVAL_USER = """逐条挑战，输出JSON数组，每条字段:
- index: 序号
- verdict: "keep"/"reject"
- reason: 一句话理由

待验证的"真政策":
{items}"""


def llm_cross_validate(items: list[dict]) -> list[dict]:
    """交叉验证：对真政策进行对抗性挑战，减少误判。"""
    from core.llm_provider import chat as llm_chat

    real_items = [it for it in items if it.get("classification") == "confirmed_real"]
    if not real_items:
        return items

    items_text = ""
    for i, it in enumerate(real_items):
        title = it.get("title", "")
        score = it.get("adjusted_score", 0)
        reason = it.get("classify_reason", "")
        items_text += f"{i+1}. [score={score}] {title}\n   原判断理由: {reason}\n\n"

    try:
        resp = llm_chat(
            system=_CROSSVAL_SYSTEM,
            user=_CROSSVAL_USER.format(items=items_text.strip()),
            temperature=0.05,
            top_p=0.1,
            top_k=1,
        )
        parsed = _parse_llm_response(resp, len(real_items))

        rejected = 0
        for i, it in enumerate(real_items):
            if i < len(parsed):
                verdict = parsed[i].get("verdict", "keep")
                reason = parsed[i].get("reason", "")
                if verdict == "reject":
                    it["classification"] = "crossval_rejected"
                    it["adjusted_score"] = 0
                    it["classify_reason"] = f"交叉验证拒绝: {reason}"
                    rejected += 1
                else:
                    it["crossval_reason"] = reason

        if rejected > 0:
            log.info(f"  [交叉验证] 拒绝 {rejected}/{len(real_items)} 条")

    except Exception as e:
        log.warning("交叉验证LLM失败: %s", e)

    return items


# ── 第2次LLM调用：行业影响深度 ─────────────────────────────────────────────────

_SECTOR_IMPACT_SYSTEM = """你是A股行业分析师。针对每条已确认的真政策，评估对各相关行业的影响深度。

impact含义：
- 1.0 = 直接受益（政策直接作用于该行业，如消费补贴→消费行业）
- 0.7 = 间接受益（政策通过产业链传导，如基建投资→钢铁/建材）
- 0.3 = 边缘影响（政策略微利好，如环保政策→新能源）
- 0.0 = 无影响

特别注意政府融资类政策的行业影响：
- 主权债券/国债/专项债发行 → 银行(0.7,承销+流动性)、非银金融(0.7,债券市场活跃)
- 降准降息 → 银行(1.0)、房地产(0.7)、非银金融(0.7)
- 财政拨款/补贴 → 对应受益行业(1.0)

输出纯JSON数组，不要解释文字。"""

_SECTOR_IMPACT_USER = """逐条分析，输出JSON数组，每条字段:
- index: 序号
- impacts: {{"行业": impact值}} — 只列impact>0的行业

新闻:
{items}"""


def llm_analyze_sector_impact(items: list[dict]) -> list[dict]:
    """第2次LLM调用：分析真政策对各行业的影响深度。"""
    from core.llm_provider import chat as llm_chat

    real_items = [it for it in items if it.get("classification") == "confirmed_real"]
    if not real_items:
        return items

    sectors_str = "/".join(STANDARD_SECTORS)
    all_impacts: list[dict] = []

    for batch_start in range(0, len(real_items), _BATCH_SIZE):
        batch = real_items[batch_start:batch_start + _BATCH_SIZE]

        items_text = ""
        for i, it in enumerate(batch):
            idx = batch_start + i + 1
            title = it.get("title", "")
            sectors = ",".join(it.get("sectors", []))
            score = it.get("adjusted_score", 0)
            items_text += f"{idx}. [score={score}] {title}\n   影响行业: {sectors}\n\n"

        try:
            resp = llm_chat(
                system=_SECTOR_IMPACT_SYSTEM,
                user=_SECTOR_IMPACT_USER.format(items=items_text.strip()),
                temperature=0.05,
                top_p=0.1,
                top_k=1,
            )
            parsed = _parse_llm_response(resp, len(batch))
            all_impacts.extend(parsed)
        except Exception as e:
            log.warning("行业深度LLM失败: %s", e)
            all_impacts.extend([{}] * len(batch))

    # 写回items
    for i, it in enumerate(real_items):
        if i < len(all_impacts):
            impacts = all_impacts[i].get("impacts", {})
            if isinstance(impacts, dict):
                it["sector_impacts"] = {k: min(max(float(v), 0), 1) for k, v in impacts.items() if k in STANDARD_SECTORS}
            else:
                it["sector_impacts"] = {}
        else:
            it["sector_impacts"] = {}

    return items


# ── 第3次LLM调用：持续性 + 落地速度 ────────────────────────────────────────────

_DURATION_SYSTEM = """你是A股政策分析师。评估每条真政策的持续性和落地速度。

持续性(duration):
- long = 长期(>1年): 基建投资、税制改革、产业规划
- medium = 中期(3-12月): 消费补贴周期、专项债发行计划
- short = 短期(<3月): 一次性事件、单次操作

落地速度(speed):
- fast = 快速(<1月): 央行降准、直接拨款
- medium = 中速(1-3月): 文件印发后执行
- slow = 慢速(>3月): 需要地方配套、长期规划

输出纯JSON数组，不要解释文字。"""

_DURATION_USER = """逐条分析，输出JSON数组，每条字段:
- index: 序号
- duration: "long"/"medium"/"short"
- speed: "fast"/"medium"/"slow"

新闻:
{items}"""


def llm_analyze_duration(items: list[dict]) -> list[dict]:
    """第3次LLM调用：分析政策持续性和落地速度。"""
    from core.llm_provider import chat as llm_chat

    real_items = [it for it in items if it.get("classification") == "confirmed_real"]
    if not real_items:
        return items

    all_durations: list[dict] = []

    for batch_start in range(0, len(real_items), _BATCH_SIZE):
        batch = real_items[batch_start:batch_start + _BATCH_SIZE]

        items_text = ""
        for i, it in enumerate(batch):
            idx = batch_start + i + 1
            title = it.get("title", "")
            score = it.get("adjusted_score", 0)
            items_text += f"{idx}. [score={score}] {title}\n\n"

        try:
            resp = llm_chat(
                system=_DURATION_SYSTEM,
                user=_DURATION_USER.format(items=items_text.strip()),
                temperature=0.05,
                top_p=0.1,
                top_k=1,
            )
            parsed = _parse_llm_response(resp, len(batch))
            all_durations.extend(parsed)
        except Exception as e:
            log.warning("持续性LLM失败: %s", e)
            all_durations.extend([{}] * len(batch))

    # 写回items
    _DUR_MAP = {"long": 1.0, "medium": 0.7, "short": 0.4}
    _SPD_MAP = {"fast": 1.0, "medium": 0.7, "slow": 0.4}
    for i, it in enumerate(real_items):
        if i < len(all_durations):
            r = all_durations[i]
            it["duration"] = r.get("duration", "medium")
            it["duration_weight"] = _DUR_MAP.get(it["duration"], 0.7)
            it["speed"] = r.get("speed", "medium")
            it["speed_weight"] = _SPD_MAP.get(it["speed"], 0.7)
        else:
            it["duration"] = "medium"
            it["duration_weight"] = 0.7
            it["speed"] = "medium"
            it["speed_weight"] = 0.7

    return items


def _parse_llm_response(resp: str, expected_count: int) -> list[dict]:
    """解析LLM返回的JSON数组，容错处理。"""
    # 提取JSON数组
    resp = resp.strip()

    # 尝试直接解析
    try:
        result = json.loads(resp)
        if isinstance(result, list):
            return result
    except json.JSONDecodeError:
        pass

    # 尝试提取 ```json ... ``` 块
    m = re.search(r'\[.*\]', resp, re.DOTALL)
    if m:
        try:
            result = json.loads(m.group())
            if isinstance(result, list):
                return result
        except json.JSONDecodeError:
            pass

    # 尝试逐行提取JSON对象
    objects = []
    for m in re.finditer(r'\{[^{}]+\}', resp):
        try:
            obj = json.loads(m.group())
            if "index" in obj or "is_real" in obj:
                objects.append(obj)
        except json.JSONDecodeError:
            pass

    if objects:
        return objects

    # 全部失败
    return [{}] * expected_count


# ══════════════════════════════════════════════════════════════════════════════
# 聚合 & 月度因子
# ══════════════════════════════════════════════════════════════════════════════


def aggregate_daily(items: list[NewsItem]) -> DailyAggregate:
    """将一天的政策新闻聚合为数值因子。"""
    if not items:
        return DailyAggregate(
            policy_total_score=0.0, policy_composite_score=0.0,
            policy_real_count=0, policy_fake_count=0,
            policy_report_count=0, active_sectors="",
        )
    real = [it for it in items if it.get("classification") == "confirmed_real"]
    fake = [it for it in items if it.get("classification") == "confirmed_fake"]
    report_items = [it for it in items if it.get("source") == "研报聚合"]
    sectors: set[str] = set()
    for it in real:
        sectors.update(it.get("sectors", []))

    # direction修正: negative政策反向计分
    def _dir_mult(it: NewsItem) -> float:
        d = it.get("direction", "positive")
        if d == "negative":
            return -1.0
        return 1.0

    total_score = sum(_dir_mult(it) * it.get("adjusted_score", 0) for it in real)
    # 综合分 = 每条真政策的 score × direction × duration_weight × speed_weight 之和
    composite = sum(
        _dir_mult(it) * it.get("adjusted_score", 0)
        * it.get("duration_weight", 0.7)
        * it.get("speed_weight", 0.7)
        for it in real
    )

    return DailyAggregate(
        policy_total_score=round(total_score, 2),
        policy_composite_score=round(composite, 2),
        policy_real_count=len(real),
        policy_fake_count=len(fake),
        policy_report_count=len(report_items),
        active_sectors="|".join(sorted(sectors)),
    )


def build_monthly_policy_factors() -> pd.DataFrame:
    """从已有policy JSON提取政策信号，生成月度因子。"""
    POLICY_DIR.mkdir(parents=True, exist_ok=True)
    policy_files = sorted(f for f in POLICY_DIR.glob("*.json") if f.stem[0:4].isdigit())
    if not policy_files:
        log.info("  [WARN] 无policy JSON")
        return pd.DataFrame()

    monthly: dict[str, list[dict]] = {}
    for fpath in policy_files:
        try:
            data = json.loads(fpath.read_text(encoding="utf-8"))
        except Exception:
            continue
        try:
            dt = date.fromisoformat(data.get("date", fpath.stem))
        except ValueError:
            continue
        mk = dt.strftime("%Y-%m")
        monthly.setdefault(mk, []).extend(data.get("items", []))

    rows = [{"month": mk, **aggregate_daily(its)} for mk, its in sorted(monthly.items())]
    df = pd.DataFrame(rows)
    MONTHLY_POLICY_FILE.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(MONTHLY_POLICY_FILE, index=False, encoding="utf-8-sig")
    log.info(f"  [OK] 月度政策因子: {len(df)}行 -> {MONTHLY_POLICY_FILE}")
    return df


# ── 周度因子：LLM×3取均值 ─────────────────────────────────────────────────────

def build_weekly_policy_factors() -> pd.DataFrame:
    """滚动窗口周度因子：每日报每天算7天窗口+14天窗口，LLM×3取均值。

    每天输出一行:
      - date: 基准日期
      - score_7d: 最近7天政策总分均值
      - score_14d: 最近14天政策总分均值
      - momentum: score_7d - score_14d (加速/减速)
      - llm_rounds: LLM投票轮数
    """
    POLICY_DIR.mkdir(parents=True, exist_ok=True)
    WEEKLY_POLICY_DIR.mkdir(parents=True, exist_ok=True)

    policy_files = sorted(f for f in POLICY_DIR.glob("*.json") if f.stem[0:4].isdigit())
    if not policy_files:
        log.info("  [WARN] 无policy JSON")
        return pd.DataFrame()

    # 读取所有daily数据：优先factor/daily/（LLM），回退news/raw/（关键词）
    daily_scores: list[tuple[str, float, float, int, str]] = []
    signal_dir = RAW_NEWS_DIR

    all_dates: set[str] = set()
    for fpath in policy_files:
        all_dates.add(fpath.stem)
    if signal_dir.exists():
        for fpath in signal_dir.glob("*.json"):
            all_dates.add(fpath.stem)

    for dt_str in sorted(all_dates):
        # 优先读LLM分析结果
        policy_path = POLICY_DIR / f"{dt_str}.json"
        signal_path = signal_dir / f"{dt_str}.json"

        agg = None
        if policy_path.exists():
            try:
                data = json.loads(policy_path.read_text("utf-8"))
                agg = data  # 平铺格式，date在第一位
            except Exception:
                pass

        if agg:
            daily_scores.append((
                dt_str,
                agg.get("policy_total_score", 0),
                agg.get("policy_composite_score", 0),
                agg.get("policy_real_count", 0),
                agg.get("active_sectors", ""),
            ))
        elif signal_path.exists():
            # 回退到关键词评分
            try:
                data = json.loads(signal_path.read_text("utf-8"))
                items = data.get("items", [])
                score_sum = sum(it.get("score", 0) for it in items if it.get("score", 0) > 0)
                real = len([it for it in items if it.get("score", 0) >= 5])
                daily_scores.append((dt_str, score_sum, score_sum, real, ""))
            except Exception:
                pass

    daily_scores.sort(key=lambda x: x[0])
    dates = [d[0] for d in daily_scores]

    # 滚动窗口：每天算7d和14d
    rows = []
    for i, (dt, _, _, _, _) in enumerate(daily_scores):
        out_path = WEEKLY_POLICY_DIR / f"{dt}.json"
        if out_path.exists():
            try:
                cached = json.loads(out_path.read_text("utf-8"))
                rows.append(cached)
                continue
            except Exception:
                pass

        # 7天窗口
        start_7 = max(0, i - 6)
        window_7 = daily_scores[start_7:i + 1]
        score_7d = round(sum(d[1] for d in window_7) / len(window_7), 2)
        composite_7d = round(sum(d[2] for d in window_7) / len(window_7), 2)
        real_7d = round(sum(d[3] for d in window_7) / len(window_7), 1)

        # 14天窗口
        start_14 = max(0, i - 13)
        window_14 = daily_scores[start_14:i + 1]
        score_14d = round(sum(d[1] for d in window_14) / len(window_14), 2)
        composite_14d = round(sum(d[2] for d in window_14) / len(window_14), 2)
        real_14d = round(sum(d[3] for d in window_14) / len(window_14), 1)

        # 动量 = 7d - 14d (正=加速，负=减速)
        momentum = round(score_7d - score_14d, 2)

        # 合并行业
        sectors_7 = set()
        for d in window_7:
            if d[4]:
                sectors_7.update(d[4].split("|"))

        row = {
            "date": dt,
            "score_7d": score_7d,
            "composite_7d": composite_7d,
            "real_7d": real_7d,
            "score_14d": score_14d,
            "composite_14d": composite_14d,
            "real_14d": real_14d,
            "momentum": momentum,
            "active_sectors": "|".join(sorted(sectors_7)),
        }
        out_path.write_text(json.dumps(row, ensure_ascii=False, indent=2), encoding="utf-8")
        rows.append(row)

    df = pd.DataFrame(rows)
    weekly_csv = DATA_DIR / "historical" / "policy_factors_weekly.csv"
    df.to_csv(weekly_csv, index=False, encoding="utf-8-sig")
    log.info(f"  [OK] 周度政策因子: {len(df)}行 -> {weekly_csv}")

    # 统计
    log.info(f"  7d均分: {df['score_7d'].mean():.1f}  14d均分: {df['score_14d'].mean():.1f}")
    log.info(f"  动量均值: {df['momentum'].mean():.2f}  正(加速)天数: {(df['momentum']>0).sum()}")
    return df


# ── 月度因子：滚动28天窗口 ─────────────────────────────────────────────────────

def build_monthly_from_weekly() -> pd.DataFrame:
    """从周度因子计算月度因子（每天滚动28天窗口）。"""
    MONTHLY_FACTOR_DIR.mkdir(parents=True, exist_ok=True)

    # 读取所有weekly JSON
    weekly_files = sorted(WEEKLY_FACTOR_DIR.glob("*.json"))
    if not weekly_files:
        log.info("  [WARN] 无周度因子，先跑 build_weekly_policy_factors")
        return pd.DataFrame()

    # 构建DataFrame
    rows = []
    for f in weekly_files:
        try:
            data = json.loads(f.read_text("utf-8"))
            rows.append(data)
        except Exception:
            continue

    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)

    # 滚动28天窗口
    monthly_rows = []
    for i in range(len(df)):
        window = df.iloc[max(0, i - 27):i + 1]  # 最近28天
        dt = df.iloc[i]["date"]

        monthly_rows.append({
            "date": dt.strftime("%Y-%m-%d"),
            "score_28d": round(window["score_7d"].mean(), 2),
            "composite_28d": round(window["composite_7d"].mean(), 2),
            "real_28d": round(window["real_7d"].mean(), 1),
            "momentum_28d": round(window["momentum"].mean(), 2),
            "days_used": len(window),
            "active_sectors": "|".join(
                sorted(set(s for s in window["active_sectors"].dropna() if s))
            ),
        })

    mdf = pd.DataFrame(monthly_rows)

    # 保存每日JSON
    saved = 0
    for _, row in mdf.iterrows():
        out_path = MONTHLY_FACTOR_DIR / f"{row['date']}.json"
        out_path.write_text(json.dumps(row.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        saved += 1

    log.info(f"  [OK] 月度政策因子(28天滚动): {saved}天 -> {MONTHLY_FACTOR_DIR}")
    return mdf


# ── 行业关键词（与 dynamic_pool.py / policy_pool_backtest.py 一致）──────────

_FUND_SECTOR_KEYWORDS: dict[str, tuple[str, ...]] = {
    "新能源": ("新能源", "碳中和", "锂", "电池", "光伏", "风电", "储能", "充电桩", "电动车"),
    "科技": ("半导体", "芯片", "AI", "人工智能", "算力", "云计算", "软件", "数字经济", "互联网", "科技"),
    "消费": ("消费", "零售", "汽车", "家电", "餐饮", "旅游"),
    "基建": ("基建", "铁路", "公路", "水利", "城建"),
    "医药": ("医药", "医疗", "创新药", "疫苗", "生物", "健康"),
    "金融": ("银行", "保险", "券商", "地产", "房地产"),
    "军工": ("军工", "国防", "航天", "航空"),
}


def _classify_fund_sector(name: str) -> str | None:
    """从基金名称推断行业。"""
    for sector, keywords in _FUND_SECTOR_KEYWORDS.items():
        if any(kw in name for kw in keywords):
            return sector
    return None


def _classify_stock_sector(stock_name: str) -> str | None:
    """从股票名称推断行业。"""
    _STOCK_SECTOR_KEYWORDS: dict[str, tuple[str, ...]] = {
        "新能源": ("新能源", "锂", "电池", "光伏", "风电", "储能", "充电桩", "阳光电源", "宁德时代", "比亚迪"),
        "科技": ("半导体", "芯片", "AI", "算力", "云计算", "软件", "互联网", "科技", "信息", "电子", "光学"),
        "消费": ("消费", "零售", "汽车", "家电", "餐饮", "旅游", "食品", "饮料", "白酒", "乳业"),
        "基建": ("基建", "铁路", "公路", "水利", "城建", "建筑", "水泥", "钢铁", "建材"),
        "医药": ("医药", "医疗", "创新药", "疫苗", "生物", "健康", "制药", "药业"),
        "金融": ("银行", "保险", "券商", "证券", "信托", "地产", "房地产"),
        "军工": ("军工", "国防", "航天", "航空", "兵器", "船舶"),
    }
    for sector, keywords in _STOCK_SECTOR_KEYWORDS.items():
        if any(kw in stock_name for kw in keywords):
            return sector
    return None


def _compute_fund_sector_weights(
    fund_code: str, holdings: pd.DataFrame,
) -> dict[str, float]:
    """计算基金在各行业的持仓权重占比。返回 {sector: weight_pct}。"""
    fund_h = holdings[holdings["fund_code"] == fund_code]
    if fund_h.empty:
        return {}
    total_w = fund_h["weight_pct"].sum()
    if total_w < 1e-8:
        return {}
    sector_weights: dict[str, float] = {}
    for _, row in fund_h.iterrows():
        sector = _classify_stock_sector(str(row.get("stock_name", "")))
        if sector:
            sector_weights[sector] = sector_weights.get(sector, 0) + row["weight_pct"]
    return {s: w / total_w for s, w in sector_weights.items()}


def build_fund_policy_factor(
    universe_csv: Path | None = None,
    holdings_csv: Path | None = None,
) -> pd.DataFrame:
    """构建per-fund-per-month的政策敏感度因子。

    支持两种模式:
    1. 从月度因子CSV读取（只有policy_total_score，无行业深度）
    2. 从每日policy JSON读取（有sector_impacts/duration/speed，计算综合因子）

    输出: month, fund_code, policy_factor, policy_sector_match, policy_total_score
    """
    if universe_csv is None:
        universe_csv = _ROOT / "data" / "historical" / "funds_universe.csv"
    if holdings_csv is None:
        holdings_csv = _ROOT / "data" / "reports" / "fund_holdings.csv"

    # 1. 读取基金universe
    universe = pd.read_csv(universe_csv)
    universe["code6"] = universe["code"].astype(str).str.zfill(6)

    # 2. 读取持仓
    holdings = pd.DataFrame()
    if holdings_csv.exists():
        holdings = pd.read_csv(holdings_csv, dtype={"fund_code": str, "stock_code": str})
        holdings["fund_code"] = holdings["fund_code"].str.zfill(6)

    # 3. 预计算每只基金的行业权重
    fund_sector_cache: dict[str, dict[str, float]] = {}
    if not holdings.empty:
        for code in universe["code6"]:
            fund_sector_cache[code] = _compute_fund_sector_weights(code, holdings)

    # 4. 从每日policy JSON聚合月度数据（保留sector_impacts等详细信息）
    policy_files = sorted(f for f in POLICY_DIR.glob("*.json") if f.stem[0:4].isdigit())
    if not policy_files:
        log.info("  [WARN] 无policy JSON")
        return pd.DataFrame()

    monthly_items: dict[str, list[dict]] = {}
    for fpath in policy_files:
        try:
            data = json.loads(fpath.read_text(encoding="utf-8"))
        except Exception:
            continue
        try:
            dt = date.fromisoformat(data.get("date", fpath.stem))
        except ValueError:
            continue
        mk = dt.strftime("%Y-%m")
        monthly_items.setdefault(mk, []).extend(data.get("items", []))

    # 5. 构建 per-fund-per-month 因子
    rows = []
    for month, items in sorted(monthly_items.items()):
        real_items = [it for it in items if it.get("classification") == "confirmed_real"]
        if not real_items:
            continue

        # 聚合该月所有真政策的行业影响
        sector_impact_agg: dict[str, float] = {}
        total_score = 0.0
        total_composite = 0.0
        active_sectors: set[str] = set()

        for it in real_items:
            score = it.get("adjusted_score", 0)
            dur_w = it.get("duration_weight", 0.7)
            spd_w = it.get("speed_weight", 0.7)
            total_score += score
            total_composite += score * dur_w * spd_w
            active_sectors.update(it.get("sectors", []))

            # 聚合行业影响深度
            for sector, impact in it.get("sector_impacts", {}).items():
                sector_impact_agg[sector] = max(sector_impact_agg.get(sector, 0), float(impact))

        # 对每只基金计算匹配度
        for _, urow in universe.iterrows():
            code = urow["code6"]
            name = str(urow.get("name", ""))
            sw = fund_sector_cache.get(code, {})

            # 基础匹配：持仓在活跃行业中的权重
            base_match = sum(sw.get(s, 0) for s in active_sectors) if active_sectors else 0.0

            # 深度匹配：用sector_impacts加权（如果有）
            if sector_impact_agg:
                deep_match = sum(sw.get(s, 0) * sector_impact_agg.get(s, 0) for s in sw)
            else:
                deep_match = base_match

            # 兜底：基金名匹配
            if deep_match < 1e-8 and active_sectors:
                fund_sector = _classify_fund_sector(name)
                if fund_sector and fund_sector in active_sectors:
                    deep_match = sector_impact_agg.get(fund_sector, 1.0)
                    base_match = 1.0

            top_sector = max(sw, key=sw.get) if sw else (_classify_fund_sector(name) or "")

            rows.append({
                "month": month,
                "fund_code": code,
                "policy_factor": round(total_composite * deep_match, 2),
                "policy_sector_match": round(deep_match, 3),
                "policy_total_score": round(total_score, 2),
                "policy_composite_score": round(total_composite, 2),
                "fund_sector": top_sector,
                "active_sectors": "|".join(sorted(active_sectors)),
            })

    df = pd.DataFrame(rows)
    out_path = _ROOT / "data" / "historical" / "fund_policy_factors_monthly.csv"
    df.to_csv(out_path, index=False, encoding="utf-8-sig")
    log.info(f"  [OK] 基金政策因子: {len(df)}行 -> {out_path}")
    return df


# ══════════════════════════════════════════════════════════════════════════════
# 每日运行
# ══════════════════════════════════════════════════════════════════════════════


def run_daily_policy() -> None:
    """每日政策信号：从news/raw读取 → LLM批量分析 → 保存到factor/daily/。"""
    DAILY_FACTOR_DIR.mkdir(parents=True, exist_ok=True)
    today = date.today()
    out_path = DAILY_FACTOR_DIR / f"{today.isoformat()}.json"

    log.info(f"[policy] {today} LLM批量分析")

    # 1. 从news/raw读取已拉取的数据（不再重复拉取）
    log.info("  读取news/raw...")
    items: list[dict] = fetch_policy_items(today)
    report_items = fetch_report_policy_signals(today)
    items.extend(report_items)
    log.info(f"    政策新闻{len(items) - len(report_items)}条, 研报{len(report_items)}条")

    if not items:
        log.info("  无政策新闻")
        return

    # 2. 宏观上下文
    log.info("  拉取宏观数据...")
    macro = fetch_macro_context()
    log.info(f"    {macro}")

    # 3. LLM第1次：真伪+力度（研报聚合已有classification，跳过）
    news_items = [it for it in items if it.get("source") != "研报聚合"]
    log.info(f"  [LLM-1+X] 多数票分析 {len(news_items)} 条 ({_VOTE_COUNT}轮)...")
    analyzed = llm_analyze_with_votes(news_items, macro)
    llm_calls = max(1, (len(news_items) + _BATCH_SIZE - 1) // _BATCH_SIZE) * _VOTE_COUNT * 2
    real_count = sum(1 for it in analyzed if it.get("classification") == "confirmed_real")

    # 3b. LLM第2次：行业影响深度（只对真政策）
    if real_count > 0:
        log.info(f"  [LLM-2] 行业影响深度 ({real_count}条真政策)...")
        analyzed = llm_analyze_sector_impact(analyzed)
        llm_calls += max(1, (real_count + _BATCH_SIZE - 1) // _BATCH_SIZE)

    # 3c. LLM第3次：持续性+落地速度（只对真政策）
    if real_count > 0:
        log.info(f"  [LLM-3] 持续性+落地速度 ({real_count}条真政策)...")
        analyzed = llm_analyze_duration(analyzed)
        llm_calls += max(1, (real_count + _BATCH_SIZE - 1) // _BATCH_SIZE)

    # 3d. 标记处理链路
    now = datetime.now().isoformat()
    for it in analyzed:
        log = it.setdefault("processing_log", [])
        steps = ["fetch_policy_items"]
        if it.get("classification") == "confirmed_real":
            steps += ["llm_analyze_policy_batch", "llm_cross_validate", "llm_analyze_sector_impact", "llm_analyze_duration"]
        else:
            steps += ["llm_analyze_policy_batch"]
        log.append({"pipeline": "policy_mine.daily", "steps": steps, "at": now})
    for it in report_items:
        log = it.setdefault("processing_log", [])
        log.append({"pipeline": "policy_mine.daily", "steps": ["fetch_report_policy_signals"], "at": now})

    # 4. 合并（研报聚合 + LLM分析结果）
    all_items = analyzed + report_items

    # 5. 保存 — 因子文件：date在第一位，聚合值 + confirmed_real items
    agg = aggregate_daily(all_items)
    result: dict[str, object] = {"date": today.isoformat()}
    result.update(agg)
    result["item_count"] = len(all_items)
    result["llm_calls"] = llm_calls
    result["macro_context"] = macro
    # 保存 confirmed_real items（含 sectors/score），供 pipeline.py 提取信号
    real_items = [it for it in all_items if it.get("classification") == "confirmed_real"]
    result["items"] = [
        {
            "title": it.get("title", ""),
            "sectors": it.get("sectors", []),
            "adjusted_score": it.get("adjusted_score", 0),
            "direction": it.get("direction", "positive"),
            "duration_weight": it.get("duration_weight", 0.7),
            "speed_weight": it.get("speed_weight", 0.7),
            "source": it.get("source", ""),
        }
        for it in real_items
    ]
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    # 6. 详细信号写入 news/raw/（供 policy_report.py 读取）
    raw_out = DATA_DIR / "news" / "raw" / f"{today.isoformat()}.json"
    raw_out.parent.mkdir(parents=True, exist_ok=True)
    raw_result: dict[str, object] = {"date": today.isoformat(), "items": all_items}
    raw_out.write_text(json.dumps(raw_result, ensure_ascii=False, indent=2), encoding="utf-8")

    # 打印统计
    stats: dict[str, int] = {}
    for it in all_items:
        c = it.get("classification", "unknown")
        stats[c] = stats.get(c, 0) + 1

    log.info("[OK] %d 条 -> %s", len(all_items), out_path)
    log.info("  分类: %s", ", ".join(f"{k}={v}" for k, v in stats.items()))
    log.info("  LLM调用: %d 次", llm_calls)

    # 明细
    for it in all_items:
        tag = "+++" if it.get("classification") == "confirmed_real" else "---"
        label = it.get("title", "") or it.get("source", "")
        score = it.get("adjusted_score", 0)
        direction = it.get("direction", "positive")
        sectors = ",".join(it.get("sectors", []))
        if it.get("classification") == "confirmed_real":
            dur = it.get("duration", "?")
            spd = it.get("speed", "?")
            impacts = it.get("sector_impacts", {})
            imp_str = ",".join(f"{k}={v:.1f}" for k, v in impacts.items()) if impacts else ""
            dir_tag = " ⚠利空" if direction == "negative" else ""
            log.info(f"    [{tag}] {label[:40]:<40s} score={score:>4.1f} [{sectors:<8s}] dur={dur} spd={spd} impact={imp_str}{dir_tag}")
        else:
            log.info(f"    [{tag}] {label[:50]}")


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--monthly", action="store_true", help="生成月度政策因子(4周均值)")
    parser.add_argument("--weekly", action="store_true", help="生成周度政策因子(7d/14d滚动)")
    parser.add_argument("--fund-factor", action="store_true", help="生成per-fund政策敏感度因子")
    args = parser.parse_args()

    if args.fund_factor:
        build_monthly_from_weekly()
        df = build_fund_policy_factor()
        if not df.empty:
            active = df[df["policy_factor"] > 0]
            log.info(f"\n  有政策匹配的基金-月: {len(active)}/{len(df)}")
            if not active.empty:
                log.info(active.groupby("month").agg(
                    matched=("policy_factor", lambda x: (x > 0).sum()),
                    avg_score=("policy_total_score", "first"),
                ).to_string())
    elif args.monthly:
        df = build_monthly_from_weekly()
        if not df.empty:
            log.info(df.to_string(index=False))
    elif args.weekly:
        df = build_weekly_policy_factors()
        if not df.empty:
            log.info(df.tail(20).to_string(index=False))
    else:
        run_daily_policy()


if __name__ == "__main__":
    main()
