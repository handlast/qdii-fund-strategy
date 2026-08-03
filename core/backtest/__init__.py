"""统一回测框架：一个引擎 + 可插拔模块。

用法：
    from core.backtest import BacktestConfig, BacktestData, run_backtest
    config = BacktestConfig(name="红利因子", date_range=("2026-01-01", "2026-06-30"))
    data = BacktestData.load(config)
    results = run_backtest(config, data)
"""

from core.backtest.data import BacktestData
from core.backtest.canonical import (
    CanonicalJSONError,
    canonical_json_bytes,
    canonical_json_sha256,
    canonical_json_text,
    canonicalize_json,
    write_canonical_json,
)
from core.backtest.engine import BacktestConfig, MonthResult, run_backtest
from core.backtest.personal_research import (
    DEFAULT_PERSONAL_RESEARCH_CONTRACT,
    FeeBand,
    FeeSchedule,
    HoldingLot,
    PersonalResearchContract,
    PersonalResearchContractError,
    calculate_personal_research_returns,
    next_available_nav,
    replay_personal_lots,
)
from core.backtest.replay import (
    INPUT_MANIFEST_MISMATCH,
    InputManifestMismatch,
    build_input_manifest,
    canonical_result_payload,
    canonical_result_sha256,
    input_manifest_sha256,
    load_input_manifest,
    verify_input_manifest,
    write_input_manifest,
)
from core.backtest.position import apply_equal_weight, apply_quality_weight, apply_regime
from core.backtest.report import compare_strategies, print_fund_details, print_summary, save_csv
from core.backtest.score import score_combined, score_factors, score_quality
from core.backtest.select import select_by_factor, select_by_holdings, select_by_sector, select_qdii, select_universe

__all__ = [
    "BacktestData",
    "CanonicalJSONError",
    "canonicalize_json",
    "canonical_json_bytes",
    "canonical_json_text",
    "canonical_json_sha256",
    "write_canonical_json",
    "BacktestConfig",
    "MonthResult",
    "run_backtest",
    "DEFAULT_PERSONAL_RESEARCH_CONTRACT",
    "FeeBand",
    "FeeSchedule",
    "HoldingLot",
    "PersonalResearchContract",
    "PersonalResearchContractError",
    "calculate_personal_research_returns",
    "next_available_nav",
    "replay_personal_lots",
    "INPUT_MANIFEST_MISMATCH",
    "InputManifestMismatch",
    "build_input_manifest",
    "canonical_result_payload",
    "canonical_result_sha256",
    "input_manifest_sha256",
    "load_input_manifest",
    "verify_input_manifest",
    "write_input_manifest",
    "select_by_sector",
    "select_by_factor",
    "select_by_holdings",
    "select_qdii",
    "select_universe",
    "score_quality",
    "score_factors",
    "score_combined",
    "apply_regime",
    "apply_equal_weight",
    "apply_quality_weight",
    "print_summary",
    "print_fund_details",
    "save_csv",
    "compare_strategies",
]
