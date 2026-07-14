"""提取框架基类。"""

from __future__ import annotations

import json
import logging
import re
from abc import ABC, abstractmethod
from datetime import date
from pathlib import Path

log = logging.getLogger(__name__)


class BaseExtractor(ABC):
    """提取器基类。"""

    name: str = ""
    fields: tuple[str, ...] = ()

    @abstractmethod
    def extract_one(self, raw_item: dict) -> dict:
        """单条raw → 结构化字段。"""

    def load_raw(self, target_date: date) -> list[dict]:
        """读取当日raw数据。子类可覆写。"""
        return []

    def save_results(self, target_date: date, items: list[dict]) -> Path:
        """保存提取结果。子类可覆写。"""
        raise NotImplementedError

    def run(self, target_date: date, items: list[dict] | None = None) -> dict:
        """完整流程：读取→提取→保存→返回统计。"""
        if items is None:
            items = self.load_raw(target_date)
        if not items:
            return {"date": str(target_date), "extractor": self.name, "item_count": 0}

        extracted = []
        for item in items:
            try:
                result = self.extract_one(item)
                if result:
                    extracted.append(result)
            except Exception as e:
                log.debug("%s extract_one failed: %s", self.name, e)

        out_path = self.save_results(target_date, extracted)
        log.info("  %s %s: %d/%d items → %s", self.name, target_date, len(extracted), len(items), out_path.name)
        return {
            "date": str(target_date),
            "extractor": self.name,
            "item_count": len(extracted),
            "total_raw": len(items),
            "output": str(out_path),
        }


class RuleExtractor(BaseExtractor):
    """规则提取器：纯Python逻辑，无外部调用。"""
    pass


class LLMExtractor(BaseExtractor):
    """LLM提取器：调用本地小模型评分。"""

    system_prompt: str = ""
    vote_count: int = 1
    batch_size: int = 15
    llm_model: str | None = None

    def llm_score_batch(self, items: list[dict], prompt_template: str) -> list[dict]:
        """批量LLM评分。返回 [{index, llm_score, llm_reason}, ...]。"""
        from core.llm_provider import chat

        results = []
        for i in range(0, len(items), self.batch_size):
            batch = items[i:i + self.batch_size]
            prompt = prompt_template.format(
                items="\n".join(f"[{j}] {json.dumps(it, ensure_ascii=False)[:200]}" for j, it in enumerate(batch))
            )
            all_votes: list[list[dict]] = []
            for _ in range(self.vote_count):
                try:
                    resp = chat(
                        system=self.system_prompt,
                        user=prompt,
                        model=self.llm_model,
                    )
                    parsed = self._parse_llm_json(resp)
                    if parsed:
                        all_votes.append(parsed)
                except Exception as e:
                    log.debug("LLM call failed: %s", e)

            if all_votes:
                merged = self._merge_votes(all_votes, len(batch))
                results.extend(merged)
            else:
                results.extend([{"index": j, "llm_score": 0, "llm_reason": ""} for j in range(len(batch))])

        return results

    def _parse_llm_json(self, resp: str) -> list[dict] | None:
        """从LLM响应中提取JSON数组（非贪婪，跳过markdown代码块）。"""
        resp = re.sub(r'```json\s*', '', resp)
        resp = re.sub(r'```\s*', '', resp)
        m = re.search(r'\[.*\]', resp, re.DOTALL)
        if not m:
            return None
        try:
            return json.loads(m.group())
        except json.JSONDecodeError:
            return None

    def _merge_votes(self, votes: list[list[dict]], count: int) -> list[dict]:
        """多轮投票合并（中位数）。"""
        results = []
        for j in range(count):
            scores = []
            reasons = []
            for vote in votes:
                for item in vote:
                    if item.get("index") == j:
                        scores.append(item.get("llm_score", 0))
                        reasons.append(item.get("llm_reason", ""))
                        break
            if scores:
                scores.sort()
                mid = len(scores) // 2
                median = (scores[mid - 1] + scores[mid]) / 2 if len(scores) % 2 == 0 else scores[mid]
                best_reason = reasons[mid] if mid < len(reasons) else ""
                results.append({"index": j, "llm_score": median, "llm_reason": best_reason})
            else:
                results.append({"index": j, "llm_score": 0, "llm_reason": ""})
        return results
