# 2026-07-03 前端补全 — 5项改动

## 改动清单

### 1. IC测试Tab补充列
- `renderIcTestResults()` 新增 ICIR / Pearson IC / IC正率 三列
- 并行加载 `/api/ic` 数据合并渲染
- 因子名可点击弹出详情弹窗

### 2. 政策因子Tab五维雷达图
- 新增 `loadPolicyRadar()` 从 `/api/daily_factor_range` 读取五维数据
- ECharts radar 图展示当日评分（资金规模/落地速度/持续时间/确定性/意外程度）
- 堆叠面积图展示历史五维趋势，支持1月/3月/半年范围切换

### 3. 后端新增3个API
- `GET /api/ic/detail?factor=xxx` — 单因子详情（5种IC方法对比、来源、方向）
- `GET /api/factor/correlation` — 因子间Pearson相关性矩阵
- `POST /api/factor/combine` — 因子组合（等权/IC加权/CVXPY优化）

### 4. 因子详情弹窗
- 点击因子名弹出模态框
- 展示来源、方向、ICIR、Pearson IC、IC正率、期数
- 多方法IC对比柱状图（spearman/kendall/pearson/ols/mi）

### 5. 相关性矩阵热力图 + 组合功能
- 因子库Tab新增"相关性矩阵"按钮
- ECharts heatmap 展示因子间Pearson相关系数，高相关标红
- 组合功能区域：复选框选择因子 + 下拉选方法 + 运行按钮
- 结果展示：组合IC、ICIR、IC正率、年化收益、最大回撤 + IC序列图

## 文件改动
- `api/server.py` — 新增3个API端点
- `api/index.html` — 政策雷达图区域 + 因子库弹窗/相关性/组合HTML
- `api/static/app.js` — 5个新函数 + 2个函数修改

## 代码审查修复 (同日)
1. `cache._meta` 私有属性访问 → 改用 `get_registry()` 读 direction
2. 删除 `api_factor_correlation` 中未使用的 `load_nav_data` import
3. 删除 `api_factor_combine` 中未使用的 `build_monthly_dates` import
4. `drawPolicyRadar` 的 `.then()` 加 `.catch()` 错误处理
5. `runCombine` 改用 `fetchJson2` + null 检查
6. `api_factor_combine` 增加 `method` 白名单校验（equal/ic/cvxpy）
