"""LLM提取器：政策新闻 — 1次LLM调用输出全部因子字段。"""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from datetime import date
from pathlib import Path

from core.config import DATA_DIR
from core.extraction.base import LLMExtractor
from core.schemas import (
    normalize_llm_bool,
    normalize_policy_direction,
    normalize_policy_impacts,
    normalize_policy_score,
)

log = logging.getLogger(__name__)

SIGNAL_DIR = DATA_DIR / "raw" / "signal"
FACTOR_DIR = DATA_DIR / "factor" / "daily"


def _get_standard_sectors() -> tuple[str, ...]:
    from core.schemas import STANDARD_SECTORS
    return STANDARD_SECTORS


# ── 合并 prompt：1次调用出全部字段 ─────────────────────────────────────

_SYSTEM = """你是A股政策分析师。逐条判断新闻是否为真政策信号，并评估行业影响。

真政策（is_real=true）= 满足以下任一：
1. 政府资金落地：财政补贴拨款、超长期特别国债、专项资金、转移支付、农业保险赔付
2. 税收优惠：增值税减免、所得税优惠、留抵退税
3. 政府融资：专项债/国债/地方债/主权债券发行
4. 国资操作：汇金增持、社保基金、央企重组、国资入场
5. 正式文件：国务院/部委审议通过、印发、部署、通知
6. 央行操作：降准、降息、MLF、逆回购、结构性货币政策
7. 政策效果报道：已出台政策正在落地（如"多地优化公积金政策"），score减半
8. 地方政策：省级以上政府出台的具体措施

假政策（is_real=false）：
- 纯情绪词/市场预测/分析师观点/传闻/"有望""或将"
- 外国政策（美联储/日本央行/欧洲央行等）
- 党建宣传、人事选举、文化活动
- 纯经济数据统计（不涉及新政策）

政策措辞定性规则：
- "鼓励""引导""支持"：查有无配套补贴。有资金→正常评分；无资金→score≤2
- "规范""提质升级""专项整治""清理""淘汰落后产能"：direction="negative"
- "扩大内需""促进消费"：有消费券/补贴→score高；仅方向性→score低

评分标准(score 0-10):
- 10: 中央财政直接拨款/降准降息
- 8-9: 新增专项债/国债/央企增持
- 6-7: 再融资/展期/国务院文件（有配套资金）
- 5: 政策效果报道/地方政策
- 2-4: "鼓励引导"类（有资金）/"重点培育"类
- 1: 仅方向性表态
- 0: 喊口号/外国/无关
- 负分: 规范/整治/清理类

行业影响(impacts): 对每个受影响行业评估影响深度(-3到+3):
+3: 重大利好（直接补贴/减税）, +2: 明显利好, +1: 轻微利好
-1: 轻微利空, -2: 明显利空（限制/整顿）, -3: 重大利空

输出纯JSON数组，不要任何解释文字。"""

_USER = """逐条分析，输出JSON数组，每条字段:
- index: 序号
- is_real: true/false
- score: 0-10
- direction: "positive"/"negative"/"neutral"
- impacts: [{{sector, score}}]  — 受影响行业及影响深度(-3~+3)
- duration: "长期"/"中期"/"短期"

行业归属规则:
房地产/住建/公积金→房地产,建筑装饰,建筑材料
银行/保险/券商→银行,非银金融
政府融资/国债/专项债→银行,非银金融
钢铁/有色/煤炭/化工/建材→钢铁,有色金属,煤炭,基础化工,建筑材料
半导体/芯片/AI/软件→电子,计算机,通信,传媒
光伏/锂电/储能→电力设备
汽车/新能源车→汽车
家电/消费电子→家用电器
白酒/食品/零售→食品饮料,商贸零售
医药/生物→医药生物
军工/航天→国防军工

新闻:
{items}"""

_DURATION_MAP = {"长期": 1.0, "中期": 0.7, "短期": 0.4}
_DIRECTION_MAP = {"positive": 1.0, "negative": -1.0, "neutral": 0.5}


class PolicyLLMExtractor(LLMExtractor):
    name = "policy"
    system_prompt = _SYSTEM
    vote_count = 1
    batch_size = 15
    llm_model = None
    fields = ("title", "score", "direction", "composite_score", "impacts", "duration_weight")

    def extract_one(self, raw_item: dict) -> dict:
        raise NotImplementedError

    def load_raw(self, target_date: date) -> list[dict]:
        items = []
        for subdir in ("cctv", "news"):
            path = SIGNAL_DIR / subdir / f"{target_date}.json"
            if not path.exists():
                continue
            try:
                data = json.loads(path.read_text("utf-8"))
                raw = data.get("items", data) if isinstance(data, dict) else data
                for it in raw:
                    it["_source_dir"] = subdir
                items.extend(raw)
            except Exception:
                pass
        return items

    def run(self, target_date: date, items: list[dict] | None = None) -> dict:
        from core.llm_provider import chat as llm_chat

        if items is None:
            items = self.load_raw(target_date)
        if not items:
            self.save_results(target_date, [])
            return {"date": str(target_date), "extractor": self.name, "item_count": 0}

        sectors_str = "/".join(_get_standard_sectors())
        all_results = []

        for i in range(0, len(items), self.batch_size):
            batch = items[i:i + self.batch_size]
            items_text = self._format_batch(batch)
            user = _USER.format(items=items_text)

            try:
                resp = llm_chat(system=self.system_prompt, user=user,
                                model=self.llm_model, temperature=0, top_p=1.0)
                parsed = self._parse_llm_json(resp)
            except Exception as e:
                log.debug("policy llm failed: %s", e)
                parsed = None

            for j, it in enumerate(batch):
                r = parsed[j] if parsed and j < len(parsed) else {}
                if not isinstance(r, dict):
                    r = {}
                try:
                    result = self._build_item(it, r)
                except (TypeError, ValueError, OverflowError) as e:
                    log.debug("policy item %d malformed: %s", i + j, e)
                    continue
                if result["is_real"]:
                    all_results.append(result)

        self.save_results(target_date, all_results)
        log.info("  policy %s: %d/%d real items", target_date, len(all_results), len(items))
        return {
            "date": str(target_date),
            "extractor": self.name,
            "item_count": len(all_results),
            "total_raw": len(items),
        }

    def _format_batch(self, batch: list[dict]) -> str:
        lines = []
        for j, it in enumerate(batch):
            title = it.get("title", "")
            content = it.get("content", "")
            line = f"{j}. {title}"
            if content and content != title:
                line += f"\n   {content[:200]}"
            lines.append(line)
        return "\n\n".join(lines)

    def _build_item(self, raw: dict, r: dict) -> dict:
        is_real = normalize_llm_bool(r.get("is_real", False))
        score = normalize_policy_score(r.get("score", 0))
        direction = normalize_policy_direction(r.get("direction", "neutral"))
        dir_weight = _DIRECTION_MAP.get(direction, 0.0)

        dur_text = r.get("duration", "短期")
        if not isinstance(dur_text, str):
            dur_text = "短期"
        dur_weight = 0.4
        for k, v in _DURATION_MAP.items():
            if k in dur_text:
                dur_weight = v
                break

        clean_impacts = normalize_policy_impacts(r.get("impacts", []))

        composite = score * dir_weight * dur_weight

        return {
            "title": raw.get("title", ""),
            "is_real": is_real,
            "score": score,
            "direction": direction,
            "composite_score": round(composite, 2),
            "impacts": clean_impacts,
            "duration_weight": dur_weight,
        }

    def save_results(self, target_date: date, items: list[dict]) -> Path:
        out_dir = FACTOR_DIR
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{target_date}.json"

        existing = {}
        if out_path.exists():
            try:
                existing = json.loads(out_path.read_text("utf-8"))
            except Exception:
                pass

        result = dict(existing)
        result["date"] = str(target_date)

        # 聚合因子
        scores = [it["composite_score"] for it in items]
        sector_scores: dict[str, list[float]] = defaultdict(list)
        for it in items:
            for imp in it.get("impacts", []):
                sector_scores[imp["sector"]].append(imp["score"])

        result["policy"] = {
            "composite": round(sum(scores), 2) if scores else 0.0,
            "count": len(items),
            "positive": sum(1 for s in scores if s > 0),
            "negative": sum(1 for s in scores if s < 0),
            "sectors": {
                sec: round(sum(vals) / len(vals), 2)
                for sec, vals in sorted(sector_scores.items(), key=lambda x: -abs(sum(x[1])))
            },
            "items": items,
        }

        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return out_path
