# Official Check Checklist

## Per-Code Minimum

For each scoped fund code, record one row with:

| Field | Required |
| --- | --- |
| `fund_code` | yes |
| `fund_name` | yes or UNKNOWN |
| `manager` | yes or UNKNOWN |
| `share_class` | yes or UNKNOWN |
| `pool_role` | pilot / parent / frozen_gap |
| `official_url` | manager or CSRC formal URL |
| `official_artifact` | frozen path under `downloads/` when content retained |
| `official_nav_fields` | exact labels or API field names observed |
| `official_adjusted_nav_terms` | `none_observed` or exact terms found |
| `official_visible_publish_revision` | what was/wasn't found |
| `official_access_note` | HTTP/TLS/login outcome |
| `adjusted_nav_status` | usually `NOT_FOUND_ON_REVIEWED_OFFICIAL_PUBLIC_PAGES` until proven |

## Discovery Order Hints

1. Manager official site fund detail HTML
2. Same-origin official JSON/API used by the manager site
3. CSRC disclosure platform formal pages (not guessed 404 shells)
4. Parent share-class page when C-class page is thin

## Aggregator Columns (secondary)

Keep separate from official columns:

- `aggregator_unit_nav_DWJZ`
- `aggregator_acc_nav_LJJZ`
- `aggregator_adjusted_nav` (must stay `no` unless explicit FQ field proven)
- `aggregator_sample_dates`

## Label Mapping

| Observed Chinese / API | Treat as | Notes |
| --- | --- | --- |
| 单位净值 / DWJZ / netValue | unit_nav | not adjusted |
| 基金净值 (manager pages) | usually unit_nav | record raw label; do not invent 复权 |
| 累计净值 / LJJZ / totalNetValue | acc_nav | never adjusted |
| 复权净值 / 复权单位净值 / 总回报净值 | adjusted_nav candidate | only if source semantics explicit |
| 涨跌幅 / onchange / JZZZL | return proxy | basis UNKNOWN unless documented |

## SPA / API Pattern

If homepage is a JS shell:

1. Extract `/static/js/app.*.js`
2. Search for `/api/` fund list endpoints
3. Call with browser-like `Referer`/`Accept`
4. Freeze JSON; extract the fundCode object
5. Still mark missing static detail HTML if not found

## Language Guardrail

Missing any scoped code's official check:

- Correct: 本轮已审查的免费公开路线未闭合
- Forbidden: 所有免费官方路线均不能闭合 / free official path is globally impossible
