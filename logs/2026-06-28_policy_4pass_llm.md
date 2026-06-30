# 2026-06-28 政策信号4次LLM调用 + 交叉验证

## 改动
- `tools/policy_signal.py` 新增3个LLM调用函数
- LLM提示词放宽：增加"政策效果报道""地方政策"也算真政策
- 评分标准明确：10/7-9/5-6/1-4/0分档
- 行业匹配改为连续值：用持仓股票名称推断行业权重

## 架构
```
数据采集 → LLM-1(真伪+力度) → LLM-X(交叉验证) → LLM-2(行业深度) → LLM-3(持续性+速度) → 聚合
```

## 4次LLM调用
| 调用 | 函数 | 提示词 | 输出 |
|------|------|--------|------|
| LLM-1 | `llm_analyze_policy_batch()` | 真政策标准 | is_real, score, sectors |
| LLM-X | `llm_cross_validate()` | 对抗性挑战 | keep/reject |
| LLM-2 | `llm_analyze_sector_impact()` | 行业影响深度 | sector_impacts 0-1 |
| LLM-3 | `llm_analyze_duration()` | 持续性+落地速度 | duration, speed |

## 因子公式
```
composite = Σ(score × duration_weight × speed_weight)  # 每条真政策
policy_factor = composite × deep_match                  # per-fund
deep_match = Σ(持仓行业权重 × sector_impact)             # 持仓×行业深度
```

## 验证结果
- 25条新闻 → LLM-1: 5条真政策 → LLM-X: 拒绝2条 → 3条硬政策
- 总分: 26.09, composite: 12.78
- 消费基金: 12.78 (100%匹配)
- 金融基金: 7.97 (62%匹配)
- 科技基金: 1.94 (15%匹配)
- LLM调用: 5次, 延迟: ~90s, 成本: 0元

## 交叉验证效果
- "国内联播快讯"(score=10) → 被拒绝（农业保险赔付不够具体）
- "家庭消费政策"(score=3) → 被拒绝（旧政策效果描述，非新宣布）
- 消费以旧换新、欧元债、公积金政策 → 通过验证
