# tsfresh 自动因子挖掘 (2026-06-30)

## 背景

当前因子挖掘全部基于手写规则（market_mine.py、report_mine.py、custom_factors.py），
覆盖~55个因子。缺少自动化的特征发现手段，无法从NAV时间序列中挖掘隐含模式。

## 改动

### 1. 安装 tsfresh

```
pip install tsfresh  →  tsfresh-0.21.2 + pywavelets-1.9.0 + stumpy-1.14.1
```

EfficientFCParameters: 73个特征函数（统计/分位数/自相关/熵/趋势/频域/峰谷/变化/分段）。

### 2. 新建 `scripts/factor_tsfresh.py`

自动因子挖掘脚本，替代手写规则：

| 步骤 | 说明 |
|------|------|
| 数据加载 | NAV日收益率 → tsfresh长格式 (id, time, value) |
| 特征提取 | EfficientFCParameters，分块处理避免OOM |
| IC测试 | 截面Spearman IC，forward_days=20，月频 |
| 因子注册 | 按\|IC\|降序取Top N，记录挖掘方法和计算方式 |
| 输出 | `data/factor/tsfresh/tsfresh_registry.json` + `tsfresh_features.csv` |

边界校验：
- NAV最少252天，IC测试最少30只基金
- 去除全NaN列和常数列
- 禁用慢速特征（matrix_profile, query_similarity_count）

异常处理：
- JSON解析失败 → skip + warning
- chunk提取失败 → 跳过该chunk，不中断
- IC样本数 < 3月 → 跳过该因子

### 3. 更新 `core/schemas.py`

新增 `TsfreshFactor` TypedDict，声明tsfresh因子注册条目类型。

### 4. 更新 `docs/factor_library.md`

新增第九节：tsfresh自动挖掘因子，包含特征函数分类、注册格式、边界校验说明。

## 文件变更

| 文件 | 操作 |
|------|------|
| `scripts/factor_tsfresh.py` | **新建** — tsfresh自动因子挖掘 |
| `core/schemas.py` | 更新 — 新增TsfreshFactor类型 |
| `docs/factor_library.md` | 更新 — 新增第九节tsfresh因子 |
| `logs/2026-06-30_tsfresh_factor_mining.md` | **新建** — 本日志 |

## 验证

```bash
# 语法检查
python -c "import ast; ast.parse(open('scripts/factor_tsfresh.py', encoding='utf-8').read())"

# 导入检查
python -c "from core.schemas import TsfreshFactor"

# 运行挖掘
python scripts/factor_tsfresh.py --min-nav 252 --forward 20 --top 20
```

## 与现有脚本的关系

| 脚本 | 因子来源 | 因子数 | 状态 |
|------|----------|--------|------|
| market_mine.py | K线技术指标 | 13 | 保留（市场宽度因子tsfresh无法替代） |
| report_mine.py | 研报聚合 | 29 | 保留（结构化数据，非时间序列） |
| custom_factors.py | NAV手写规则 | 8 | **可被tsfresh替代** |
| factor_tsfresh.py | NAV自动提取 | 73候选→Top N | **新增** |

tsfresh主要替代custom_factors.py的手写规则，市场和研报因子因数据结构不同保留原脚本。
