"""政策信号系统测试：保护回测引擎不被改坏。

运行: pytest tests/test_policy_mine.py -v
"""

import json
import sys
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

class TestPolicyScoring:
    """score_policy_text 和 classify_policy 的正确性。"""

    def test_subsidy_keywords(self):
        from tools.policy_mine import score_policy_text
        r = score_policy_text("政府发布财政补贴政策")
        assert r["subsidy_score"] >= 1

    def test_tax_keywords(self):
        from tools.policy_mine import score_policy_text
        r = score_policy_text("减税降费措施出台")
        assert r["tax_score"] >= 1

    def test_bond_keywords(self):
        from tools.policy_mine import score_policy_text
        r = score_policy_text("发行特别国债1万亿")
        assert r["bond_score"] >= 1

    def test_soe_keywords(self):
        from tools.policy_mine import score_policy_text
        r = score_policy_text("中央汇金增持银行股")
        assert r["soe_score"] >= 1

    def test_political_keywords(self):
        from tools.policy_mine import score_policy_text
        r = score_policy_text("习近平考察山东德州")
        assert r["political_score"] >= 1
        assert r["total_score"] >= 2.0  # political_weight=2.0

    def test_fake_keywords_reduce_score(self):
        from tools.policy_mine import score_policy_text
        r_real = score_policy_text("财政补贴100亿")
        r_fake = score_policy_text("财政补贴100亿 据传闻 有望实施")
        assert r_fake["total_score"] < r_real["total_score"]

    def test_sector_detection(self):
        from tools.policy_mine import score_policy_text
        r = score_policy_text("新能源汽车补贴政策")
        assert "新能源" in r["sectors"] or "消费" in r["sectors"]

    def test_political_classifies_as_likely_real(self):
        from tools.policy_mine import score_policy_text, classify_policy, MacroValidator
        r = score_policy_text("习近平考察农业农村现代化")
        c = classify_policy(r, MacroValidator())
        assert c["classification"] == "likely_real"

    def test_empty_text_scores_zero(self):
        from tools.policy_mine import score_policy_text
        r = score_policy_text("")
        assert r["total_score"] == 0
        assert r["dims_active"] == 0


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
        if not nav_dir.exists():
            pytest.skip("无 nav 目录")
        csvs = list(nav_dir.glob("*.csv"))
        assert len(csvs) > 10, f"NAV文件太少: {len(csvs)}"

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

    def test_dynamic_pool_generates(self):
        """动态池能生成（不报错）。"""
        from tools.dynamic_pool import build_dynamic_policy_pool
        codes = build_dynamic_policy_pool(use_main_force=False)
        assert isinstance(codes, list)


# ── 关键词可编辑性 ─────────────────────────────────────────────────────────

class TestKeywordEditability:
    """确保AI编辑JSON后系统能正确加载。"""

    def test_reload_keywords(self):
        """修改JSON后重新加载能生效。"""
        import tools.policy_mine as ps
        # 清除缓存
        ps._KEYWORDS_CACHE = None
        kw = ps._load_keywords()
        assert "subsidy" in kw
        assert len(kw["subsidy"]) > 0

    def test_json_matches_defaults(self):
        """JSON中的关键词数量应与默认值一致（初始状态）。"""
        data = json.loads((_ROOT / "config" / "signal_keywords.json").read_text(encoding="utf-8"))
        from tools.policy_mine import _DEFAULT_KEYWORDS
        for dim in ("subsidy", "tax", "bond", "soe", "political", "fake"):
            assert len(data[dim]) == len(_DEFAULT_KEYWORDS[dim]), \
                f"{dim}: JSON有{len(data[dim])}个, 默认有{len(_DEFAULT_KEYWORDS[dim])}个"
