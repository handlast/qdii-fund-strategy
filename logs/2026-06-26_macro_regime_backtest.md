# 2026-06-26 宏观场景分类回测引擎

## 重构: tools/factor_backtest.py

**原版**: 静态全量回测，用单一验证年份的收益穷举 5 因子权重
**新版**: 宏观场景分类回测引擎，将 2016-2026 划分为 3 个场景，分别找最优权重

### 核心改动

1. **宏观场景分类器** `classify_regime(vix, dgs10, dxy_mom)`
   - 紧缩防御: VIX>28 或 DGS10>4.5% 或 (DGS10>4.0% + DXY强势)
   - 宽松进攻: VIX<18 且 DGS10<3.5%
   - 常态震荡: 其他

2. **FRED 10 年历史数据** `fetch_fred_history()`
   - VIXCLS, DGS10, DTWEXBGS 三个系列
   - 用 pandas_datareader 直接拉取

3. **Phase 1: 5 因子基金选择穷举** `backtest_fund_selection()`
   - 3573 种权重组合（归一化后 0.05~0.60 合法区间）
   - 每个场景分别回测，找 top 3 权重

4. **Phase 2: 16 因子评分随机搜索** `backtest_scoring_weights()`
   - 720 种 Dirichlet 采样权重
   - 接入真实 FRED 宏观因子（VIX/DGS10/DXY/credit spread）

5. **自动更新** `auto_update_dynamic_weights()`
   - `--apply` 标志自动更新 `get_dynamic_weights()` 中的场景权重
   - 16 因子评分权重不自动更新（市场级信号无法区分基金，保持人工调优）

### 验证结果（sample=20, years=10, 21个场景时期）

| 场景 | Sharpe | 任期 | 规模 | 回撤 | 经理性 | 含义 |
|------|--------|------|------|------|--------|------|
| 紧缩防御 | 20% | 20% | 20% | 20% | 20% | 均衡防守，无单一因子主导 |
| 宽松进攻 | 25% | 12% | 12% | **38%** | 12% | Sharpe+回撤双核，牛市也要控回撤 |
| 常态震荡 | **45%** | 9% | 9% | 27% | 9% | Sharpe 为王，好基金自己说话 |

- 紧缩防御：均等权重最优 — 恐慌市场无单一因子能预测，全面防守
- 宽松进攻：回撤权重 38% — 牛市中回撤控制仍是第一要务
- 常态震荡：Sharpe 45% — 正常市场中 Sharpe 是最强选基因子
- 场景数据量：宽松 7 段 664 天、紧缩 3 段 112 天、常态 11 段 713 天

### 改动文件

1. `tools/factor_backtest.py` — 完全重写（~780 行）
2. `tools/macro_monitor.py` — get_dynamic_weights 恢复原版（测试后还原）
3. `core/config.py` — 评分权重恢复原版（测试后还原）

### 使用方法

```bash
python tools/factor_backtest.py              # 完整回测（默认 10 年，50 只基金）
python tools/factor_backtest.py --apply      # 回测 + 自动更新 get_dynamic_weights
python tools/factor_backtest.py --years 5    # 只用最近 5 年（更快）
python tools/factor_backtest.py --sample 30  # 采样 30 只基金（更快）
```

### 后续改进

- 接入完整市场数据（S&P 500, VIX, credit spread）优化 16 因子评分权重
- 增加 Sharpe 比率/最大回撤作为回测指标（目前只看收益率）
- 增加滚动窗口回测验证稳定性
