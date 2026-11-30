"""政策信号系统测试：保护回测引擎不被改坏。

运行: pytest tests/test_policy_mine.py -v
"""

import json
import sys
from datetime import date
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))


# ── 关键词JSON校验 ─────────────────────────────────────────────────────────

class TestKeywordsSchema:
    """signal_keywords.json 格式校验。"""

    KW_PATH = _ROOT / "config" / "signal_keywords.json"

    def test_file_exists(self):
        assert self.KW_PATH.exists(), f"关键词文件不存在: {self.KW_PATH}"

    def test_json_parseable(self):
        data = json.loads(self.KW_PATH.read_text(encoding="utf-8"))
        assert isinstance(data, dict)

    def test_has_meta(self):
        data = json.loads(self.KW_PATH.read_text(encoding="utf-8"))
        assert "_meta" in data
        assert isinstance(data["_meta"]["version"], int)

    def test_has_all_dimensions(self):
        data = json.loads(self.KW_PATH.read_text(encoding="utf-8"))
        for dim in ("subsidy", "tax", "bond", "soe", "political", "fake"):
            assert dim in data, f"缺少维度: {dim}"
            assert isinstance(data[dim], list), f"{dim} 必须是 list"
            assert len(data[dim]) > 0, f"{dim} 不能为空"

    def test_keywords_are_strings(self):
        data = json.loads(self.KW_PATH.read_text(encoding="utf-8"))
        for dim in ("subsidy", "tax", "bond", "soe", "political", "fake"):
            for i, kw in enumerate(data[dim]):
                assert isinstance(kw, str) and kw.strip(), f"{dim}[{i}] 必须是非空字符串"

    def test_has_sectors(self):
        data = json.loads(self.KW_PATH.read_text(encoding="utf-8"))
        assert "sectors" in data
        assert isinstance(data["sectors"], dict)
        for s in ("新能源", "科技", "消费", "基建", "医药", "金融", "军工"):
            assert s in data["sectors"], f"缺少行业: {s}"

    def test_no_duplicate_keywords(self):
        data = json.loads(self.KW_PATH.read_text(encoding="utf-8"))
        seen = {}
        for dim in ("subsidy", "tax", "bond", "soe", "political"):
            for kw in data[dim]:
                if kw in seen:
                    pytest.fail(f"关键词 '{kw}' 重复于 {seen[kw]} 和 {dim}")
                seen[kw] = dim

    def test_schema_validator_passes(self):
        from core.schemas import validate_keywords_file
        ok, msgs = validate_keywords_file(self.KW_PATH)
        assert ok, f"Schema校验失败: {msgs}"


# ── 政策信号评分 ──────────────────────────────────────────────────────────

class TestPolicyMineCurrentFlow:
    """当前 LLM + 五维评分流程的接口契约。"""

    def test_fetch_policy_items_excludes_legacy_report_items(self, tmp_path, monkeypatch):
        import tools.policy_mine as ps

        raw_dir = tmp_path / "raw"
        raw_dir.mkdir()
        (raw_dir / "2026-07-04.json").write_text(
            json.dumps(
                {
                    "items": [
                        {"source": "央视新闻", "title": "政策落地"},
                        {"source": "研报聚合", "title": "研报热度"},
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        monkeypatch.setattr(ps, "SIGNAL_POLICY_DIR", raw_dir)

        items = ps.fetch_policy_items(date(2026, 7, 4))

        assert [item["title"] for item in items] == ["政策落地"]

    def test_llm_analyze_policy_batch_parses_and_normalizes(self, monkeypatch):
        import tools.policy_mine as ps

        def fake_llm_call(**kwargs):
            return """
            ```json
            [
              {
                "index": 1,
                "is_real": true,
                "score": 12,
                "direction": "positive",
                "sectors": ["银行", "不存在行业"],
                "reason": "降准已落地",
                "dimensions": {
                  "fund_scale": {"value": 11, "reason": "释放流动性"},
                  "landing_speed": {"value": 9, "reason": "立即实施"}
                },
                "sector_details": {
                  "银行": {"impact": 1.5, "mechanism": "改善流动性"},
                  "不存在行业": {"impact": 1, "mechanism": "应过滤"}
                }
              },
              {
                "index": 2,
                "is_real": false,
                "score": 6,
                "direction": "neutral",
                "sectors": ["汽车"],
                "reason": "传闻未确认",
                "dimensions": null,
                "sector_details": {}
              }
            ]
            ```
            """

        monkeypatch.setattr(ps, "_llm_call_with_retry", fake_llm_call)
        items = [
            {"source": "测试", "title": "央行降准0.5个百分点", "content": ""},
            {"source": "测试", "title": "市场传闻汽车补贴", "content": ""},
        ]

        result = ps.llm_analyze_policy_batch(items, macro_context="LPR 3.00%")

        assert result[0] is items[0]
        assert result[1] is items[1]
        real, fake = result
        assert real["classification"] == "confirmed_real"
        assert real["adjusted_score"] == 10
        assert real["sectors"] == ["银行"]
        assert real["dimensions"]["fund_scale"] == {"value": 10, "reason": "释放流动性"}
        assert real["dimensions"]["duration"] == {"value": 5, "reason": "默认值"}
        assert real["sector_details"] == {"银行": {"impact": 1, "mechanism": "改善流动性"}}
        assert fake["classification"] == "confirmed_fake"
        assert fake["adjusted_score"] == 6
        assert fake["dimensions"] is None
        assert fake["sector_details"] == {}

    def test_aggregate_daily_uses_confirmed_real_and_dimensions(self):
        from tools.policy_mine import aggregate_daily

        dims_10 = {
            k: {"value": 10, "reason": ""}
            for k in ("fund_scale", "landing_speed", "duration", "certainty", "surprise")
        }
        dims_5 = {
            k: {"value": 5, "reason": ""}
            for k in ("fund_scale", "landing_speed", "duration", "certainty", "surprise")
        }
        items = [
            {
                "title": "降准落地",
                "classification": "confirmed_real",
                "adjusted_score": 8,
                "direction": "positive",
                "sectors": ["银行"],
                "dimensions": dims_10,
            },
            {
                "title": "行业整治",
                "classification": "confirmed_real",
                "adjusted_score": 3,
                "direction": "negative",
                "sectors": ["非银金融"],
                "dimensions": dims_5,
            },
            {
                "title": "研报热度",
                "source": "研报聚合",
                "classification": "confirmed_real",
                "adjusted_score": 2,
                "sectors": ["银行"],
            },
            {
                "title": "补贴传闻",
                "classification": "confirmed_fake",
                "adjusted_score": 9,
                "sectors": ["汽车"],
            },
        ]

        agg = aggregate_daily(items)

        assert agg["policy_real_count"] == 2
        assert agg["policy_fake_count"] == 1
        assert agg["policy_report_count"] == 1
        assert agg["policy_scored_count"] == 2
        assert agg["policy_total_score"] == 5
        assert agg["policy_composite_score"] == 6.5
        assert agg["active_sectors"] == "银行|非银金融"
        assert agg["policy_fund_scale"] == 7.5
        assert agg["policy_landing_speed"] == 7.5

    def test_neutral_direction_does_not_contribute_to_aggregate(self):
        from tools.policy_mine import aggregate_daily

        dims = {
            key: {"value": 10, "reason": ""}
            for key in ("fund_scale", "landing_speed", "duration", "certainty", "surprise")
        }
        agg = aggregate_daily(
            [
                {
                    "classification": "confirmed_real",
                    "adjusted_score": 7,
                    "direction": "neutral",
                    "sectors": ["银行"],
                    "dimensions": dims,
                }
            ]
        )

        assert agg["policy_total_score"] == 0
        assert agg["policy_composite_score"] == 0

    def test_run_daily_policy_writes_factor_real_items_and_raw_all_items(self, tmp_path, monkeypatch):
        import tools.policy_mine as ps

        class FixedDate(date):
            @classmethod
            def today(cls):
                return cls(2026, 7, 4)

        dims = {
            k: {"value": 8, "reason": ""}
            for k in ("fund_scale", "landing_speed", "duration", "certainty", "surprise")
        }
        source_items = [
            {"source": "测试", "title": "财政补贴落地", "content": ""},
            {"source": "测试", "title": "补贴传闻", "content": ""},
        ]
        analyzed_items = [
            {
                **source_items[0],
                "classification": "confirmed_real",
                "adjusted_score": 6,
                "direction": "positive",
                "sectors": ["汽车"],
                "dimensions": dims,
                "sector_details": {"汽车": {"impact": 1, "mechanism": "补贴拉动"}},
                "classify_reason": "财政补贴",
            },
            {
                **source_items[1],
                "classification": "confirmed_fake",
                "adjusted_score": 0,
                "direction": "neutral",
                "sectors": [],
                "dimensions": None,
                "sector_details": {},
                "classify_reason": "传闻",
            },
        ]
        monkeypatch.setattr(ps, "date", FixedDate)
        monkeypatch.setattr(ps, "DATA_DIR", tmp_path)
        monkeypatch.setattr(ps, "DAILY_FACTOR_DIR", tmp_path / "factor" / "daily")
        monkeypatch.setattr(ps, "fetch_policy_items", lambda target_date: list(source_items))
        monkeypatch.setattr(ps, "fetch_macro_context", lambda: "无宏观数据")
        monkeypatch.setattr(ps, "llm_analyze_with_votes", lambda items, macro: [dict(it) for it in analyzed_items])
        monkeypatch.setattr(ps, "run_fundamental_llm", lambda target_date: None)
        monkeypatch.setattr(ps, "compute_rolling_policy_factors", lambda: 0)

        ps.run_daily_policy()

        factor_path = tmp_path / "factor" / "daily" / "2026-07-04.json"
        raw_path = tmp_path / "news" / "raw" / "2026-07-04.json"
        factor = json.loads(factor_path.read_text(encoding="utf-8"))
        raw = json.loads(raw_path.read_text(encoding="utf-8"))

        assert factor["item_count"] == 2
        assert factor["policy_real_count"] == 1
        assert factor["policy_report_count"] == 0
        assert [it["classification"] for it in factor["items"]] == ["confirmed_real"]
        assert [it["title"] for it in factor["items"]] == ["财政补贴落地"]
        assert raw["item_count"] == 2
        assert [it["classification"] for it in raw["items"]] == [
            "confirmed_real",
            "confirmed_fake",
        ]

    def test_extract_policy_signals_ignores_legacy_report_items(self, tmp_path):
        from scripts.pipeline import extract_policy_signals

        factor_dir = tmp_path / "factor" / "daily"
        factor_dir.mkdir(parents=True)
        (factor_dir / "2026-07-04.json").write_text(
            json.dumps(
                {
                    "date": "2026-07-04",
                    "items": [
                        {
                            "source": "央视新闻",
                            "classification": "confirmed_real",
                            "adjusted_score": 6,
                            "direction": "positive",
                            "sectors": ["电子"],
                        },
                        {
                            "source": "研报聚合",
                            "classification": "confirmed_real",
                            "adjusted_score": 99,
                            "direction": "positive",
                            "sectors": ["银行"],
                        },
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        signals = extract_policy_signals(
            factor_dir,
            ("2026-07-01", "2026-07-31"),
            min_confidence=0.0,
            news_dir=tmp_path / "news" / "daily",
        )

        signal = signals["2026-07"]
        assert signal.item_count == 1
        assert "科技" in signal.sectors
        assert "金融" not in signal.sectors
        assert signal.sentiment == 6


# ── Schema校验 ─────────────────────────────────────────────────────────────

class TestSchemaValidator:
    """schemas.py 校验逻辑。"""

    def test_validate_keywords_passes(self):
        from core.schemas import validate_keywords
        data = json.loads((_ROOT / "config" / "signal_keywords.json").read_text(encoding="utf-8"))
        warnings = validate_keywords(data)
        # 不应该抛异常
        assert isinstance(warnings, list)

    def test_validate_keywords_missing_dim(self):
        from core.schemas import validate_keywords, SchemaError
        data = {
            "_meta": {"version": 1},
            "subsidy": ["补贴"],
            "tax": ["减税"],
            "bond": ["专项债"],
            "soe": ["国资"],
            "political": ["习近平"],
            "fake": ["传闻"],
            "sectors": {"科技": ["AI"]},
        }
        # 应该通过（没有重复关键词）
        validate_keywords(data)

    def test_validate_keywords_empty_dim_raises(self):
        from core.schemas import validate_keywords, SchemaError
        data = {
            "_meta": {"version": 1},
            "subsidy": [],
            "tax": ["减税"],
            "bond": ["专项债"],
            "soe": ["国资"],
            "political": ["习近平"],
            "fake": ["传闻"],
            "sectors": {"科技": ["AI"]},
        }
        with pytest.raises(SchemaError, match="不能为空"):
            validate_keywords(data)

    def test_validate_policy_output_passes(self):
        from core.schemas import validate_policy_output
        data = {
            "date": "2026-06-28",
            "items": [
                {
                    "title": "测试新闻",
                    "total_score": 1.0,
                    "classification": "gray_zone",
                    "subsidy_score": 1,
                    "political_score": 0,
                    "sectors": ["消费"],
                }
            ],
            "aggregate": {
                "policy_total_score": 1.0,
                "policy_real_count": 0,
                "policy_fake_count": 0,
            },
        }
        warnings = validate_policy_output(data)
        assert isinstance(warnings, list)

    def test_validate_policy_output_bad_classification(self):
        from core.schemas import validate_policy_output
        data = {
            "date": "2026-06-28",
            "items": [
                {"title": "test", "total_score": 1.0, "classification": "invalid_cls"}
            ],
        }
        warnings = validate_policy_output(data)
        assert any("未知" in w for w in warnings)


# ── 回测引擎 ──────────────────────────────────────────────────────────────

class TestBacktestEngine:
    """回测引擎基本功能。"""

    def test_universe_loadable(self):
        import pandas as pd
        f = _ROOT / "data" / "historical" / "funds_universe.csv"
        if not f.exists():
            pytest.skip("无 funds_universe.csv")
        df = pd.read_csv(f)
        assert len(df) > 0

    def test_nav_files_exist(self):
        nav_dir = _ROOT / "data" / "historical" / "nav"
        for code in ("012922", "017641", "021842"):
            path = nav_dir / f"{code}.csv"
            assert path.is_file(), f"缺少 tracked pilot NAV: {path}"
            assert path.stat().st_size > 0, f"pilot NAV为空: {path}"

    def test_policy_output_format(self):
        """校验最新的policy JSON格式。"""
        from core.schemas import validate_policy_file
        policy_dir = _ROOT / "data" / "policy"
        files = [f for f in policy_dir.glob("*.json") if f.name != "dynamic_pool.json"]
        if not files:
            pytest.skip("无 policy JSON")
        latest = sorted(files)[-1]
        ok, msgs = validate_policy_file(latest)
        assert ok, f"Policy格式错误: {msgs}"

    def test_dynamic_pool_generates(self, tmp_path, monkeypatch):
        """动态池能生成（不报错）。"""
        import pandas as pd
        import tools.dynamic_pool as dynamic_pool

        universe_path = tmp_path / "funds_universe.csv"
        pd.DataFrame(
            [
                {"code": "000001", "name": "测试政策基金", "type": "policy_other"},
                {"code": "000002", "name": "测试普通基金", "type": "other"},
            ]
        ).to_csv(universe_path, index=False)
        policy_dir = tmp_path / "policy"
        policy_dir.mkdir()
        holdings_path = tmp_path / "fund_holdings.csv"

        monkeypatch.setattr(dynamic_pool, "UNIVERSE_FILE", universe_path)
        monkeypatch.setattr(dynamic_pool, "POLICY_DIR", policy_dir)
        monkeypatch.setattr(dynamic_pool, "HOLDING_CACHE", holdings_path)

        codes = dynamic_pool.build_dynamic_policy_pool(use_main_force=False)
        assert codes == ["000001"]


# ── 关键词可编辑性 ─────────────────────────────────────────────────────────

class TestKeywordEditability:
    """确保关键词 JSON 仍可被 schema 层加载校验。"""

    def test_keywords_json_loads_through_schema(self):
        """修改JSON后 schema 校验仍能直接读取最新文件。"""
        from core.schemas import validate_keywords_file

        ok, msgs = validate_keywords_file(_ROOT / "config" / "signal_keywords.json")
        assert ok, f"Schema校验失败: {msgs}"

    def test_keywords_json_keeps_required_dimensions(self):
        """JSON保留所有必需维度，避免编辑时误删。"""
        data = json.loads((_ROOT / "config" / "signal_keywords.json").read_text(encoding="utf-8"))
        for dim in ("subsidy", "tax", "bond", "soe", "political", "fake"):
            assert dim in data
            assert isinstance(data[dim], list)
            assert data[dim], f"{dim} 不能为空"
