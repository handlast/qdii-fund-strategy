# 2026-06-28 政策信号改为本地LLM架构

## 改动
- `tools/policy_signal.py` 完全重写
- 删除：三层漏斗（关键词评分 + MacroValidator + classify_policy + llm_judge_gray）
- 新增：`llm_analyze_policy_batch()` — 本地gemma4批量分析
- 新增：`fetch_macro_context()` — 简化版宏观数据摘要给LLM作上下文
- 保留：数据采集函数（CCTV/CLS/研报聚合）、聚合统计、月度因子

## 架构变化
```
旧: 关键词评分 → 宏观乘数调整 → LLM判灰色地带(1-2条)
新: 数据采集 → LLM批量分析(全部条目, 1-2次调用) → 保存
```

## 验证结果
- 25条新闻 → 2次LLM调用 → 6条真政策 + 19条喊口号
- 活跃行业：基建、消费、金融 → dynamic_pool兼容
- 宏观上下文自动注入：财政+6.6%, 信贷-16.2%, M2+8.6%
- 延迟：~60s（2批，本地gemma4）
- 成本：0元
