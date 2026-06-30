# 2026-06-30 信号链路修复

## 问题
- `factor/daily/*.json` 只存聚合值，不存 items → `active_sectors=""` 永远为空
- `pipeline.py` 读 `news/daily/`（只有5天数据），无法覆盖历史
- `news_fetch.py` 覆盖 `news/raw/`，LLM 分类丢失

## 修复

### tools/policy_mine.py
- `run_daily_policy()` 第1221行：保存 `confirmed_real` items 到 `factor/daily/*.json`
- 每个 item 保留：title, sectors, adjusted_score, direction, duration_weight, speed_weight, source
- `aggregate_daily()` 的 `active_sectors` 从 real items 的 sectors 提取

### scripts/pipeline.py
- `extract_policy_signals()` 改为双数据源：
  1. 优先读 `factor/daily/` items（LLM confirmed_real）
  2. 回退读 `news/daily/` items（关键词 sectors）
- 新增 `_load_items_by_date()` 内部函数，按日期合并两个数据源
- 新增 `news_dir` 参数，CLI 默认 `NEWS_DAILY_DIR`

## 验证
```
2026-06: 8行业, 3927条信号, confidence=0.33
  军工/医药/基建/新能源/消费/环保/科技/金融
  33候选 → 18过滤后 → 18评分
```

## 待办
- 重跑 `policy_mine.py` 使历史 `factor/daily/` 文件包含 items + sectors
- 当前只有 2026-06 有 `news/daily/` 数据（5天），历史月份无信号
