# 2026-06-28 新闻管道打通动态政策红利池

## 改动
- `tools/news_pipeline.py` `_get_fund_holdings_codes()` 增加动态政策红利池作为首要股票来源
- 优先级：动态池持仓 → FUNDS重仓股 → 社保重仓兜底
- `from core.config import DATA_DIR, FUNDS` 提升为模块级导入

## 效果
- 打通前：社保重仓30只（与政策无关）
- 打通后：政策红利5只 + 社保2只 = 7只
- 研报抓取现在跟随红头文件选出来的基金持仓
