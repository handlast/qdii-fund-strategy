# Approved-Source NAV Refresh

已批准来源的 approved 池增量刷新 playbook。与采集待批准证据的 harvester 轮次
（batch_fetch.py）不同：本 lane 直接维护 `data/historical/nav/*.csv`，只允许使用
**已经人工批准**的源（见 `logs/2026-08-16_factor_registry_review.md` H 节：
`akshare_fund_open_fund_info_em`，用户确认并授权写入）。

## 何时使用

- 研究管道（tsfresh as-of / ic_alphalens / walk-forward）消费的 approved 池
  明显陈旧（例如多数基金最后日期停在数周前）。
- 判定：`python scripts/refresh_approved_nav.py --dry-run` 输出每基金最后日期分布
  与池大小。若池最后日期 = 数据源最新可用的前一日，则不刷新。
- 不要用本 lane 引入新源、不要用本 lane 做 adjusted_nav 语义判断、不要碰 Gate。

## 命令

```powershell
python scripts/refresh_approved_nav.py              # 全量刷新 approved 池
python scripts/refresh_approved_nav.py --dry-run    # 只报告，不写盘
python scripts/refresh_approved_nav.py --limit 10   # 冒烟（前 10 只）
python scripts/refresh_approved_nav.py --log-file logsefresh_nav.log  # 后台
```

后台运行（Start-Process 不带 -RedirectStandardOutput，避免调用挂起）：

```powershell
Start-Process -FilePath python -ArgumentList "scripts\refresh_approved_nav.py","--log-file","logs\refresh_nav.log" -WorkingDirectory (Get-Location).Path -WindowStyle Hidden
```

## 机制（scripts/refresh_approved_nav.py）

1. 池：`scripts/tsfresh_asof_snapshots.load_approved_nav_data(252)` —— 与
   ic_alphalens_all 相同预筛（来源身份 source_id+source_version、最大缺口）。
2. 取数：`core.data_fetcher.fetch_fund_nav_from_akshare(code, source_metadata=...)`
   —— 全量单位净值历史（成立来），沿用已批准 source_metadata。
3. 合并：concat(fetched, existing) 按 date 去重（同日期保留新值）、升序、
   只追加不删行；合并后行数不得少于原文件；`validate_nav_dataframe` 校验。
4. 写盘：`core.data_fetcher.write_nav_csv_with_metadata`（CSV + sidecar 同写）。
   失败基金不写盘（保持原文件）。
5. 并发：`run_adaptive_nav_fetch`（8 线程、1 轮临时失败重试、失败减半并发）。

## 验证

- 刷新后检查最后日期分布（如 2026-08-18 实测：198/198 成功、1.8 分钟，
  `{6-26:153, 7-30:2, 7-31:43}` -> `{8-14:2, 8-17:196}`）。
- 无未来函数衔接：`monthly_dates_with_forward(wide, 252, forward=20, months)`。
  月末 T 需要 NAV 覆盖 T+20 交易日；刷新后若仍不足（如 7-31 需要数据 >= 8-28），
  tsfresh 累积保持 no-op，不需要重跑 `update_tsfresh_oos.py`；数据到位后
  运行一次编排即可自动纳入新月末。

## 边界

- 只用已批准源；`source_*` 身份不变；不改 adjusted_nav 语义；Gate 保持
  `research_only=true` / `BACKTEST_CREDIBILITY_BLOCKED` / `production_allowed=false`。
- 写盘属于数据写入：执行前需用户对该次刷新明确授权（本 playbook 不构成授权）。
