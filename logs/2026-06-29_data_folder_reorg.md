# 2026-06-29 数据文件夹整理 + 月度因子改为滚动窗口

## 变更内容

### 1. 重新组织数据文件夹结构，按频率分层

```
data/
├── news/raw/           — CCTV新闻原始数据（181天，全文）
├── factor/daily/       — 日频因子：LLM评分raw + 每日聚合分
├── factor/weekly/      — 周频因子：7d/14d滚动窗口 + momentum
├── factor/monthly/     — 月频因子：28天滚动窗口（每日更新）
```

旧结构 → 新结构映射：
- `signal/policy/*` → `news/raw/`（181个文件）
- `policy/*.json` → `factor/daily/`（6个文件）
- `policy/weekly/*` → `factor/weekly/`（181个文件）

### 2. 月度因子改为滚动28天窗口

**旧方案：** 按月分组取最后28天平均，每月1个值
**新方案：** 每天滚动28天窗口，每天1个值

新字段：
- `score_28d`：最近28天score_7d均值
- `composite_28d`：最近28天composite_7d均值
- `real_28d`：最近28天真政策数均值
- `momentum_28d`：最近28天动量均值
- `days_used`：窗口内实际天数
- `active_sectors`：活跃行业汇总

### 代码更新
- `tools/policy_signal.py`：更新路径常量 + 重写`build_monthly_from_weekly()`
- `tools/news_pipeline.py`：POLICY_DIR 指向 news/raw
- `scripts/batch_llm_score.py`：读 news/raw，写 factor/daily
- `scripts/batch_policy_history.py`：写 news/raw
- `scripts/compare_llm_scores.py`：读 news/raw
- `tools/policy_report.py`：读 factor/daily
- `tools/dynamic_pool.py`：读 factor/daily
- `scripts/policy_pool_backtest.py`：读 factor/daily，更新行业提取逻辑
- `scripts/rolling_factor_test.py`：读 factor/monthly JSON

### 文档更新
- `docs/data_dictionary.md`：新增第十节「政策因子数据」，更新月频因子说明

## 影响范围

所有Python脚本已更新，保留旧名作为别名确保向后兼容。

## 下一步

1. 运行 `python scripts/batch_llm_score.py` 完成LLM评分
2. 运行 `python tools/policy_signal.py --weekly` 重建周度因子
3. 月度因子已自动生成（181天）
