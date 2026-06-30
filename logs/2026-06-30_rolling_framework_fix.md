# 滚动框架修复 (2026-06-30)

## 背景

滚动IC框架有5个问题：数据泄漏、前瞻期不一致、代码重复、最低NAV天数不一致、缺少日志和参数校验。

## 修复内容

### 1. 新建 `core/factor_utils.py` — 公共因子计算模块

提取3个脚本重复的代码到单一来源：

| 函数 | 来源 | 说明 |
|------|------|------|
| `compute_nav_factors(nav, min_nav=252)` | pool_ic_test.py | 30个NAV因子 |
| `load_static_factors(code)` | robust_combine.py | 雪球+经理因子 |
| `load_universe()` | pool_ic_test.py | 基金池映射 |
| `FACTOR_DIR` (30因子) | pool_ic_test.py | NAV因子方向 |
| `STATIC_FACTOR_DIR` (11因子) | 新增 | 静态因子方向 |
| `ALL_FACTOR_DIR` (41因子) | 新增 | 合并方向映射 |

### 2. 修复 `scripts/ic_rolling_test.py`

| 改动 | 前 | 后 |
|------|----|----|
| 前瞻期 | 1天 (`shift(-1)`) | 20天 (`--forward 20`) |
| IC方法 | 时间序列IC（日频） | 截面IC（月频） |
| 因子计算 | 本地重复定义 | 导入 `core.factor_utils` |
| 参数 | 硬编码 | argparse + 参数校验 |
| 日志 | print | logging |

### 3. 修复 `scripts/ic_rolling_audit.py`

| 改动 | 前 | 后 |
|------|----|----|
| 因子计算 | 本地重复定义 | 导入 `core.factor_utils` |
| 最低NAV | 60天 | 252天 (`--min-nav 252`) |
| 最低基金数 | 30（硬编码） | 30 (`--min-funds 30`) |
| 参数 | 无 | argparse + 参数校验 |
| 日志 | print | logging |
| Bug | `cur.get(c)` 变量名错误 | 修复为 `cur.get(code)` |

### 4. 修复 `scripts/robust_combine.py`

| 改动 | 前 | 后 |
|------|----|----|
| 因子计算 | 本地重复定义 | 导入 `core.factor_utils` |
| 最低NAV | 60天 | 252天 (`--min-nav 252`) |
| 参数 | argparse（部分） | 完整argparse + 参数校验 |
| 日志 | print | logging |
| cvxpy | 无import检查 | try/except ImportError |
| 静态因子泄漏 | 无警告 | docstring明确标注 |

### 5. 更新 `scripts/pool_ic_test.py`

| 改动 | 前 | 后 |
|------|----|----|
| FACTOR_DIR | 本地定义 | 导入 `core.factor_utils` |
| load_universe | 本地定义 | 导入 `core.factor_utils` |
| DATA_DIR | `_ROOT / "data" / "historical"` | `from core.config import DATA_DIR` |
| compute_nav_factors | 保留本地（min_nav=60） | 不变 |

## 已知限制

**静态因子泄漏（未完全修复）：**
- `manager_best_return`, `avg_rating`, `fee_rate` 等来自单点CSV快照
- 跨时间不变 → OOS测试期使用与训练期相同的值
- 修复方案：需要时点版本化的因子CSV数据
- 当前处理：docstring标注警告

## 文件变更

| 文件 | 操作 |
|------|------|
| `core/factor_utils.py` | **新建** — 公共因子模块 |
| `scripts/ic_rolling_test.py` | 重写 — 截面IC + 公共模块 |
| `scripts/ic_rolling_audit.py` | 重写 — 公共模块 + 日志 |
| `scripts/robust_combine.py` | 重写 — 公共模块 + 日志 |
| `scripts/pool_ic_test.py` | 更新 — 导入公共模块 |
| `logs/2026-06-30_rolling_framework_fix.md` | **新建** — 本日志 |

## 验证

```bash
# 语法检查
python -c "import ast; ast.parse(open('core/factor_utils.py').read())"
python -c "import ast; ast.parse(open('scripts/ic_rolling_test.py').read())"
python -c "import ast; ast.parse(open('scripts/ic_rolling_audit.py').read())"
python -c "import ast; ast.parse(open('scripts/robust_combine.py').read())"
python -c "import ast; ast.parse(open('scripts/pool_ic_test.py').read())"

# 导入检查
python -c "from core.factor_utils import compute_nav_factors, FACTOR_DIR"

# 运行测试
python scripts/ic_rolling_test.py --forward 20 --min-nav 252
python scripts/ic_rolling_audit.py --min-nav 252 --forward 20
python scripts/robust_combine.py --forward 20 --min-nav 252
```
