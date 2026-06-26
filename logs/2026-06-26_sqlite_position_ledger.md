# 2026-06-26 持仓账本迁移到 SQLite

## 改动概述

将持仓+交易账本从 CSV 文件迁移到 SQLite 数据库。

## 修改文件

- **新建** `core/db.py` — SQLite 账本模块（建表、插入、查询、CSV 迁移）
- **修改** `strategies/position_tracker.py` — `load_ledger()`/`record_trade()` 切换到 DB 调用

## 改动原因

CSV 账本无去重保障、无法高效查询、跨基金汇总麻烦。SQLite 零依赖、单文件、支持并发读。

## 关键变更

1. `data/positions.db` — 新数据库文件，`trades` 表存储所有交易
2. `UNIQUE(fund_code, trade_date, action, amount)` 防重复插入
3. 首次运行自动建表 + 迁移现有 CSV 数据
4. `load_ledger()` → 委托给 `db.load_trades()`
5. `record_trade()` → 委托给 `db.insert_trade()`
6. 原 CSV 文件保留不动（备份）
