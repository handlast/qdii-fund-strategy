# 因子脚本全面重构 (2026-06-30)

## 背景

用户要求：优化因子挖掘脚本的显式声明、边界校验、参数校验、异常捕获和日志，
规范脚本命名、日志命名、文件夹命名和存储规范，规范因子命名。

## 改动总览

### 1. `core/factor_utils.py` — 变量重命名

| 旧名 | 新名 | 说明 |
|------|------|------|
| `FACTOR_DIR` | `FACTOR_DIRECTION` | 因子方向映射，避免与目录路径混淆 |
| `STATIC_FACTOR_DIR` | `STATIC_FACTOR_DIRECTION` | 同上 |
| `ALL_FACTOR_DIR` | `ALL_FACTOR_DIRECTION` | 同上 |

保留旧名作为别名（`FACTOR_DIR = FACTOR_DIRECTION`），向后兼容。

### 2. `scripts/custom_factors.py` — 日志+验证+异常处理

- 新增 `logging` 模块，替换隐式行为
- `compute_custom_factors()`: 异常从 `except Exception: pass` 改为 `log.debug` + `np.isfinite` 校验
- `main()`: 新增 `argparse` 参数校验 (`min_nav >= 60`)，`print()` → `log.info()`

### 3. `scripts/market_mine.py` — 日志+编码

- 新增 `logging` + `sys.stdout.reconfigure(encoding="utf-8")`
- `print_stats()`: `print()` → `log.info()`
- `main()`: `print()` → `log.info()`/`log.error()`

### 4. `scripts/report_mine.py` — 日志+编码+异常处理

- 新增 `logging` + `sys.stdout.reconfigure(encoding="utf-8")`
- `load_all_raw()`: 新增 JSON 解析异常处理 (`try/except`)
- `print_stats()`: `print()` → `log.info()`
- `main()`: `print()` → `log.info()`/`log.error()`

### 5. `scripts/factor_combine.py` — 日志

- 新增 `logging`
- `run_combine()`: 全部 `print()` → `log.info()`，新增空数据检查

### 6. `scripts/factor_alpha_test.py` — 日志

- 新增 `logging`
- 所有函数: `print()` → `log.info()`
- `main()`: 新增空数据检查

### 7. `scripts/normalize_factors.py` — 日志

- 新增 `logging`
- `verify_all()` / `main()`: `print()` → `log.info()`/`log.warning()`

### 8. `scripts/pool_ic_test.py` — 导入更新

- `FACTOR_DIR` → `FACTOR_DIRECTION`（导入和使用）

### 9. `scripts/ic_rolling_audit.py` — 导入更新

- `ALL_FACTOR_DIR` → `ALL_FACTOR_DIRECTION`（导入和使用）

### 10. `scripts/ic_all_sources.py` — 消除重复代码

- 删除本地 `compute_nav_factors()` (~150行)，改为 `from core.factor_utils import compute_nav_factors`
- 删除本地 `compute_custom_factors()` (~120行)，改为 `from scripts.custom_factors import compute_custom_factors`
- `NAV_FACTOR_DIR` → `NAV_FACTOR_DIRECTION`，`CUSTOM_FACTOR_DIR` → `CUSTOM_FACTOR_DIRECTION`

### 11. `scripts/morning_brief.py` — 日志

- 新增 `logging`
- `main()`: 全部 `print()` → `log.info()`/`log.error()`

### 12. `docs/factor_library.md` — 命名规范

新增第十节"命名规范"：
- 脚本命名：`{动词}_{对象}.py`
- 因子ID命名：`{来源前缀}_{因子名}`
- 日志命名：`YYYY-MM-DD_{描述}.md`
- 数据目录结构
- JSON文件格式规范

## 文件变更

| 文件 | 操作 |
|------|------|
| `core/factor_utils.py` | 更新 — 变量重命名+别名 |
| `scripts/custom_factors.py` | 更新 — 日志+验证+异常处理 |
| `scripts/market_mine.py` | 更新 — 日志+编码 |
| `scripts/report_mine.py` | 更新 — 日志+编码+异常处理 |
| `scripts/factor_combine.py` | 更新 — 日志 |
| `scripts/factor_alpha_test.py` | 更新 — 日志 |
| `scripts/normalize_factors.py` | 更新 — 日志 |
| `scripts/pool_ic_test.py` | 更新 — 导入重命名 |
| `scripts/ic_rolling_audit.py` | 更新 — 导入重命名 |
| `scripts/ic_all_sources.py` | 更新 — 消除重复代码 |
| `scripts/morning_brief.py` | 更新 — 日志 |
| `docs/factor_library.md` | 更新 — 命名规范 |
| `logs/2026-06-30_factor_scripts_refactor.md` | 新建 — 本日志 |

## 验证

```bash
# 语法检查（全部通过）
python -c "import ast; ast.parse(open('core/factor_utils.py', encoding='utf-8').read())"
python -c "import ast; ast.parse(open('scripts/custom_factors.py', encoding='utf-8').read())"
python -c "import ast; ast.parse(open('scripts/market_mine.py', encoding='utf-8').read())"
python -c "import ast; ast.parse(open('scripts/report_mine.py', encoding='utf-8').read())"
python -c "import ast; ast.parse(open('scripts/factor_combine.py', encoding='utf-8').read())"
python -c "import ast; ast.parse(open('scripts/ic_all_sources.py', encoding='utf-8').read())"
python -c "import ast; ast.parse(open('scripts/morning_brief.py', encoding='utf-8').read())"
python -c "import ast; ast.parse(open('scripts/factor_alpha_test.py', encoding='utf-8').read())"
python -c "import ast; ast.parse(open('scripts/normalize_factors.py', encoding='utf-8').read())"
python -c "import ast; ast.parse(open('scripts/pool_ic_test.py', encoding='utf-8').read())"
python -c "import ast; ast.parse(open('scripts/ic_rolling_audit.py', encoding='utf-8').read())"
```

## Codex Review 要点

- 所有 `print()` 已替换为 `logging`（一致性）
- 参数校验：`min_nav >= 60`, `forward >= 1`, `min_funds >= 10`
- 异常处理：JSON解析失败 → `log.warning` + skip，不中断
- 编码：`sys.stdout.reconfigure(encoding="utf-8")` 在需要的脚本中声明
- 变量命名：`FACTOR_DIR` → `FACTOR_DIRECTION` 消除歧义
- 消除 `ic_all_sources.py` 中 ~270行重复代码
