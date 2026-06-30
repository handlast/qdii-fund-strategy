# 2026-06-29 目录结构规范化

## 合并

| 原路径 | 新路径 | 说明 |
|--------|--------|------|
| `signal/policy/` | 删除 | 与 `news/raw/` 完全重复（180文件） |
| `signal/report/raw/` | `reports/raw_json/` | 合并到 reports 下 |
| `signal/report/*.json` | `reports/` | 顶层日报 |
| `signal/fundamental/` | `news/fundamental/` | 归入 news |
| `signal/sentiment/` | `news/sentiment/` | 归入 news |
| `reports/batch/` | 删除 | 仅1个过期文件 |
| `policy/weekly/` | 删除 | 空目录 |

## 代码路径更新

- `scripts/batch_report_fetch.py` — `signal/report/raw` → `reports/raw_json`
- `scripts/report_factor_mine.py` — `signal/report/raw` → `reports/raw_json`
- `scripts/market_data_fetch.py` — `signal/report/raw` → `reports/raw_json`
- `tools/news_pipeline.py` — `signal/report` → `reports/raw_json`，`signal/fundamental` → `news/fundamental`，`signal/sentiment` → `news/sentiment`

## 文档更新

- `docs/data_dictionary.md` — 目录结构和 14.6 节路径
- `memory/project-structure.md` — 数据文件夹结构
