# 2026-06-26 QDII 纯度因子

## 新增 `qdii_purity_score` — 第 16 个评分因子

通过天天基金持仓数据判断 QDII 基金的真实海外纯度：
- 纯字母代码 → 美股
- 5 位数字 → 港股
- 带国家后缀（JP/LN/DE 等）→ 其他海外市场
- 6 位纯数字 → A 股

纯度 = 海外持仓市值 / 总持仓市值，季度更新。

## 实测结果

| 基金 | 海外纯度 | 评分 |
|------|---------|------|
| 021842 国富全球科技 | 100% | 100 |
| 012922 易方达全球精选 | 65.6% | 31.12 |

## 权重分配

| 牛熊市 | qdii_purity_score 权重 |
|--------|----------------------|
| normal | 4% |
| strong_bull | 3% |
| panic | 2% |

15 因子 → 16 因子，三套权重均 sum=1.0。

## 改动文件

1. `core/config.py` — 新增 qdii_purity_score 到 SCORE_COMPONENTS 和三套权重
2. `core/data_fetcher.py` — 新增 fetch_qdii_purity()，集成到 fetch_market_data()
3. `core/scoring.py` — add_market_indicators() 新增 QDII 纯度因子计算
4. `core/db.py` — daily_factors 表新增 qdii_purity_score 列 + ALTER TABLE 迁移
5. `strategies/snapshot.py` — FACTOR_COLS 追加 qdii_purity_score
6. `strategies/daily_strategy.py` — suggestion_cols 追加 qdii_purity_score + score_weight_qdii_purity + qdii_purity，控制台输出追加 QDII 纯度

## 验证

- fetch_qdii_purity() 获取成功，有缓存
- 完整 daily_strategy 运行通过，qdii_purity_score=31.12（012922 海外纯度 65.6%）
- CSV/DB/控制台输出均包含新因子
- 16 因子三套权重均 sum=1.0
