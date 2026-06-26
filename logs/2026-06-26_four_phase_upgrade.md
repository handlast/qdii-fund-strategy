# 2026-06-26 四阶段升级：基因分类 + 共振 + 扫雷 + 穿透展示

## Phase 1: 基因分类 + Z-Score 宇宙隔离

### `tools/fund_screener.py`
- 新增 `UNIVERSE_KEYWORDS` 四宇宙关键词字典
- 新增 `classify_universe(fund_type, fund_name)` — 分流到偏股/偏债/混合/均衡
- 新增 `UNIVERSE_WEIGHTS` 四套因子权重（偏股重Sharpe/回撤，偏债重回撤/规模，混合重经理，均衡重行业/费率）
- 重构 `build_scores(df, cfg, weights=None)` — 支持外部传入权重覆盖默认值
- `run_screener()` 按 universe 分组打分，Z-Score 仅在同宇宙内排名，最后合并排序
- 输出新增 `universe` 列

### `tools/macro_monitor.py`
- `get_dynamic_weights()` 新增 `universe` 参数
- 防御场景下偏债型额外加权回撤控制 (+10%)，均衡型加权回撤+规模 (+5%)

## Phase 2: 跨海聪明钱共振

### `tools/macro_monitor.py`
- 新增 `compute_quarter_decay()` — 季报真空期时间衰减系数（每30天衰减20%，最低0.2）
- 新增 `build_golden_stock_pool()` — 社保重仓前50 ∪ XLY 可选消费龙头共振池
- `ssf_overlap_score()` 调用方现附带衰减系数

## Phase 3: LLM 扫雷 + 动态黑名单

### `tools/macro_monitor.py`
- 新增 `GLOBAL_STOCK_BLACKLIST` 内存级动态黑名单
- 新增 `scan_event_risks(research_text)` — LLM 扫描研报提取反垄断/丑闻/暴雷个股代码
- 新增 `check_blacklist_veto(fund_code, holdings)` — 持仓穿透一票否决
- `check_purity_batch()` 增加黑名单前置检查，命中直接剔除

### `core/config.py`
- 新增 `GLOBAL_STOCK_BLACKLIST: list[str] = []`

## Phase 4: CLI 穿透展示 + Snapshot 入库

### `tools/macro_monitor.py`
- 候选基金列表显示 `universe` 标签
- 社保重合显示带时间衰减：`[国家队重合:N] (衰减后M)`
- 季报衰减系数实时打印

### `strategies/snapshot.py`
- `FACTOR_COLS` 追加 `resonance_score`, `xly_overlap_count`, `ssf_overlap_count`

### `core/db.py`
- `daily_factors` 表新增 `resonance_score`, `xly_overlap_count`, `ssf_overlap_count` 列
- `record_daily_factors()` 新增对应参数
- `init_db()` 迁移逻辑自动 ALTER TABLE 添加新列

## 改动文件

1. `tools/fund_screener.py` — 宇宙分类 + 四套权重 + Z-Score 隔离
2. `tools/macro_monitor.py` — 共振池 + 衰减 + 黑名单 + 穿透展示
3. `core/config.py` — GLOBAL_STOCK_BLACKLIST
4. `core/db.py` — 新列 + 迁移
5. `strategies/snapshot.py` — FACTOR_COLS 扩展
