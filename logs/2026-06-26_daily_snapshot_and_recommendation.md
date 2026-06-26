# 2026-06-26 每日快照 + 投资建议引擎

## 改动概述

在 SQLite 账本基础上新增每日持仓快照表和基于近期数据的投资建议引擎。

## 修改文件

- **修改** `core/db.py` — 新增 `daily_snapshots` 表 + `record_daily_snapshot()`/`load_daily_snapshots()`/`get_latest_snapshot()`
- **修改** `strategies/position_tracker.py` — 新增 `_record_snapshot_from_signal()`/`generate_recommendation()`/`print_recommendation()`，CLI 新增 `recommend` 子命令

## 改动原因

用户要求：所有交易逻辑根据本地持仓给出建议，记录每天收益率、策略、本金净额变化，基于近期数据给出投资建议。

## 关键变更

1. `daily_snapshots` 表：记录每日净值、份额、成本、市值、日收益、累计收益、评分、策略动作
2. `run_t_strategy()` 执行后自动写入每日快照
3. `generate_recommendation()` 分析近 N 天数据的 4 个维度：
   - 收益率趋势（改善/恶化）
   - 评分走势（上升/下降）
   - 持仓成本变化（加仓/减仓/稳定）
   - 当前盈亏状态
4. 做T信号输出后自动附带投资建议
5. `recommend` 子命令可独立查询：`python strategies/position_tracker.py recommend --fund 012922`
