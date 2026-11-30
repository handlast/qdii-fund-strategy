# GP 因子挖掘与研究注册流程

GP 的输出分为三个状态，不能把“挖到”直接等同于“注册”或“可选”：

1. `discovered`：GP 产生表达式和训练结果。
2. `pending_review`：脚本根据 OOS 窗口数、OOS IC、正 IC 比例和表达式复杂度生成审核清单。
3. `research_registered`：人工确认后，才写入 GP 研究注册表；该注册表仍是 `candidate`，不进入正式选择集合。

## 标准操作

GP walk-forward 完成后会自动生成：

```text
data/factor/ic/gp_evolve_<date>.json
data/factor/ic/gp_review_<date>.json
```

若使用旧版 `gp_factor_mine.py`，将其 `gp_all_results.json` 作为输入：

```powershell
python scripts/factor_promotion.py audit `
  --input data/factor/gp/gp_all_results.json `
  --output data/research/gp_review_<date>.json
```

审核人只修改清单中的 `decision` 和批准字段：

- `decision`: `approved` 或 `rejected`
- `approved_by`
- `approved_at`
- `decision_note`

只有 `screen_status=pass` 的候选允许批准。批准后显式执行：

```powershell
python scripts/factor_promotion.py register `
  --review data/research/gp_review_<date>.json `
  --output data/factor/gp/gp_factors.json `
  --source data/factor/ic/gp_evolve_<date>.json
```

## 审核证据

每个候选至少保留：

- 表达式内容哈希形成的稳定 `candidate_id`；
- 原始因子列表和计算表达式；
- OOS 窗口 IC 序列、均值、正 IC 比例和衰减率；
- 训练参数、随机种子和源结果 SHA256；
- 审批人、审批时间和决策说明。

OOS 证据缺失、复杂度超限、重复表达式或低于门槛的候选只能保留在研究清单，不能批准。

研究注册表明确保持：

```json
{
  "research_only": true,
  "production_allowed": false,
  "gate_unlock": false,
  "selection_eligible": false
}
```

最终进入 15–20 因子组合前，还需要独立完成去相关/聚类、边际贡献、交易成本与容量、滚动 OOS 和不同市场状态验证；本流程不会按 IC 排名自动选满 15–20 个因子。
