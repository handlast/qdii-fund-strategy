from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import BacktestConfig
from strategies import daily_strategy


def _scored_fixture(pause_reason: str = "", pause_dynamic_amount: float = 16.0) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "date": pd.Timestamp("2026-07-03"),
                "nav": 1.2345,
                "score": 40.0,
                "execution_score": 40.0,
                "score_regime": "normal",
                "score_regime_raw": "normal",
                "score_fixed_weights": 40.0,
                "pause_dynamic_amount": pause_dynamic_amount,
                "pause_state": "正常",
                "pause_reason": pause_reason,
                "anti_smile_guard_active": False,
                "anti_smile_guard_reason": "",
                "fund_nav_score": 50.0,
                "price_position_score": 50.0,
                "trend_score": 50.0,
                "kline_score": 50.0,
                "flow_score": 50.0,
                "risk_appetite_score": 50.0,
                "valuation_rate_score": 50.0,
                "real_rate_score": 50.0,
                "currency_score": 50.0,
                "growth_relative_score": 50.0,
                "market_width_score": 50.0,
                "fund_premium_score": 50.0,
                "ssf_sentiment_score": 50.0,
                "qdii_purity_score": 50.0,
            }
        ]
    )


def _cfg(primary_strategy: str = "dynamic") -> BacktestConfig:
    # 本组用例验证"今日买入原因"逻辑，夹具里 execution_score == score（当日执行、
    # 无滞后）。显式 lag=0，避免依赖 config 默认 lag=1（生产路径用预滞后列
    # "执行评分_滞后"，语义见 daily_strategy.build_execution_score）。
    return BacktestConfig(
        fund_code="012922",
        output_prefix="sidecar_test",
        min_dynamic_amount=10.0,
        max_dynamic_amount=20.0,
        primary_strategy=primary_strategy,
        signal_lag_days=0,
        fund_nav_signal_lag_days=0,
    )


def _save(
    tmp_path: Path,
    monkeypatch,
    scored_df: pd.DataFrame | None = None,
    cfg: BacktestConfig | None = None,
    purchase_status: dict[str, object] | None = None,
) -> dict[str, pd.DataFrame]:
    monkeypatch.setattr(daily_strategy, "RESULTS_DIR", tmp_path)

    cfg = cfg or _cfg()
    daily_strategy.save_outputs(
        scored_df if scored_df is not None else _scored_fixture(),
        pd.DataFrame([{"策略": "test"}]),
        pd.DataFrame(),
        cfg,
        purchase_status,
    )
    prefix = tmp_path / "sidecar_test_012922"
    return {
        "suggestion": pd.read_csv(f"{prefix}_daily_suggestion.csv"),
        "latest": pd.read_csv(f"{prefix}_latest_recommendation.csv"),
        "simple": pd.read_csv(f"{prefix}_today_buy_amount.csv"),
    }


def test_today_buy_reason_uses_execution_reason_when_purchase_paused(tmp_path: Path, monkeypatch) -> None:
    model_reason = "执行评分低于恢复正常阈值42.5"
    outputs = _save(
        tmp_path,
        monkeypatch,
        scored_df=_scored_fixture(pause_reason=model_reason),
        cfg=_cfg(primary_strategy="pause_dynamic"),
        purchase_status={
            "purchase_status": "暂停申购",
            "daily_purchase_limit": 100.0,
            "min_purchase_amount": 10.0,
        },
    )

    simple = outputs["simple"]
    assert float(simple["buy_amount"].iloc[0]) == 0.0
    assert float(simple["model_amount"].iloc[0]) == 16.0
    assert simple["reason"].iloc[0] == "申购状态为暂停申购，不买"
    assert simple["model_reason"].iloc[0] == model_reason
    assert simple["execution_reason"].iloc[0] == "申购状态为暂停申购，不买"


def test_today_buy_reason_keeps_model_reason_without_execution_override(tmp_path: Path, monkeypatch) -> None:
    model_reason = "执行评分低于恢复正常阈值42.5"
    outputs = _save(
        tmp_path,
        monkeypatch,
        scored_df=_scored_fixture(pause_reason=model_reason),
        cfg=_cfg(primary_strategy="pause_dynamic"),
        purchase_status={
            "purchase_status": "开放申购",
            "daily_purchase_limit": 100.0,
            "min_purchase_amount": 10.0,
        },
    )

    simple = outputs["simple"]
    assert float(simple["buy_amount"].iloc[0]) == 16.0
    assert float(simple["model_amount"].iloc[0]) == 16.0
    assert simple["reason"].iloc[0] == model_reason
    assert simple["model_reason"].iloc[0] == model_reason
    assert simple["execution_reason"].iloc[0] == "申购状态可买，按建议金额执行"
