"""统一回测框架：一个引擎 + 可插拔模块。

用法：
    from core.backtest import BacktestConfig, BacktestData, run_backtest
    config = BacktestConfig(name="红利因子", date_range=("2026-01-01", "2026-06-30"))
    data = BacktestData.load(config)
    results = run_backtest(config, data)
"""

from importlib import import_module

from core.backtest.contract import (
    BACKTEST_CREDIBILITY_BLOCKED,
    BACKTEST_ELIGIBILITY_BLOCKED,
    CALCULATION_STATUS_RESEARCH_CONTRACT_VERIFIED,
    SOURCE_EVIDENCE_STATUS_NOT_PROVEN,
    input_manifest_sha256_for_nav,
    research_contract_fields,
    research_gate_snapshot,
)
from core.backtest.canonical import (
    CanonicalJSONError,
    canonical_json_bytes,
    canonical_json_sha256,
    canonical_json_text,
    canonicalize_json,
    write_canonical_json,
)

# Keep modules that depend on ``scripts._backtest_common`` lazy.  Research
# scripts import ``core.backtest.canonical`` directly; eagerly importing the
# engine here would make that path re-enter the partially initialized script.
_LAZY_IMPORTS = {
    "BacktestData": ("core.backtest.data", "BacktestData"),
    "BacktestConfig": ("core.backtest.engine", "BacktestConfig"),
    "MonthResult": ("core.backtest.engine", "MonthResult"),
    "run_backtest": ("core.backtest.engine", "run_backtest"),
    "DEFAULT_PERSONAL_RESEARCH_CONTRACT": (
        "core.backtest.personal_research", "DEFAULT_PERSONAL_RESEARCH_CONTRACT"
    ),
    "FeeBand": ("core.backtest.personal_research", "FeeBand"),
    "FeeSchedule": ("core.backtest.personal_research", "FeeSchedule"),
    "HoldingLot": ("core.backtest.personal_research", "HoldingLot"),
    "PersonalResearchContract": (
        "core.backtest.personal_research", "PersonalResearchContract"
    ),
    "PersonalResearchContractError": (
        "core.backtest.personal_research", "PersonalResearchContractError"
    ),
    "calculate_personal_research_returns": (
        "core.backtest.personal_research", "calculate_personal_research_returns"
    ),
    "next_available_nav": ("core.backtest.personal_research", "next_available_nav"),
    "replay_personal_lots": ("core.backtest.personal_research", "replay_personal_lots"),
    "INPUT_MANIFEST_MISMATCH": ("core.backtest.replay", "INPUT_MANIFEST_MISMATCH"),
    "InputManifestMismatch": ("core.backtest.replay", "InputManifestMismatch"),
    "build_input_manifest": ("core.backtest.replay", "build_input_manifest"),
    "canonical_result_payload": ("core.backtest.replay", "canonical_result_payload"),
    "canonical_result_sha256": ("core.backtest.replay", "canonical_result_sha256"),
    "input_manifest_sha256": ("core.backtest.replay", "input_manifest_sha256"),
    "load_input_manifest": ("core.backtest.replay", "load_input_manifest"),
    "verify_input_manifest": ("core.backtest.replay", "verify_input_manifest"),
    "write_input_manifest": ("core.backtest.replay", "write_input_manifest"),
    "apply_equal_weight": ("core.backtest.position", "apply_equal_weight"),
    "apply_quality_weight": ("core.backtest.position", "apply_quality_weight"),
    "apply_regime": ("core.backtest.position", "apply_regime"),
    "compare_strategies": ("core.backtest.report", "compare_strategies"),
    "print_fund_details": ("core.backtest.report", "print_fund_details"),
    "print_summary": ("core.backtest.report", "print_summary"),
    "save_csv": ("core.backtest.report", "save_csv"),
    "score_combined": ("core.backtest.score", "score_combined"),
    "score_factors": ("core.backtest.score", "score_factors"),
    "score_quality": ("core.backtest.score", "score_quality"),
    "select_by_factor": ("core.backtest.select", "select_by_factor"),
    "select_by_holdings": ("core.backtest.select", "select_by_holdings"),
    "select_by_sector": ("core.backtest.select", "select_by_sector"),
    "select_qdii": ("core.backtest.select", "select_qdii"),
    "select_all_universe": ("core.backtest.select", "select_all_universe"),
    "select_universe": ("core.backtest.select", "select_universe"),
    "score_by_route": ("core.backtest.routing", "score_by_route"),
    "score_by_profile": ("core.backtest.routing", "score_by_profile"),
    "score_routed": ("core.backtest.routing", "score_routed"),
    "audit_factor_applicability": (
        "core.backtest.routing", "audit_factor_applicability"
    ),
    "assess_factor_applicability": (
        "core.backtest.routing", "assess_factor_applicability"
    ),
    "FundProfile": ("core.backtest.fund_profile", "FundProfile"),
    "FundProfileRegistry": ("core.backtest.fund_profile", "FundProfileRegistry"),
    "ProfileValidationError": (
        "core.backtest.fund_profile", "ProfileValidationError"
    ),
}


def __getattr__(name: str):
    target = _LAZY_IMPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attribute_name = target
    value = getattr(import_module(module_name), attribute_name)
    globals()[name] = value
    return value

__all__ = [
    "BacktestData",
    "BACKTEST_CREDIBILITY_BLOCKED",
    "BACKTEST_ELIGIBILITY_BLOCKED",
    "CALCULATION_STATUS_RESEARCH_CONTRACT_VERIFIED",
    "SOURCE_EVIDENCE_STATUS_NOT_PROVEN",
    "input_manifest_sha256_for_nav",
    "research_contract_fields",
    "research_gate_snapshot",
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
    "select_all_universe",
    "select_universe",
    "score_by_route",
    "score_by_profile",
    "score_routed",
    "audit_factor_applicability",
    "assess_factor_applicability",
    "FundProfile",
    "FundProfileRegistry",
    "ProfileValidationError",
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
