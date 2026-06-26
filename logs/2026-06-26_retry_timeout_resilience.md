# 2026-06-26 网络超时重试与降级

## 问题

AkShare 通过网页抓取天天基金/雪球数据。极端行情日（大盘暴跌 5%）时，服务器响应极慢或接口改版，导致脚本 hang 住无法按时输出打分。

原有代码大部分 AkShare 函数**无重试、无超时、无缓存降级**，单次调用失败会阻塞整个 `fetch_market_data()` 管线。

## 解决方案

新增 `_with_retry()` 工具函数，基于 `concurrent.futures.ThreadPoolExecutor` 实现超时（Windows 兼容，`signal.alarm` 不可用）+ 指数退避重试。

### `_with_retry` 行为

- 超时：通过 `ThreadPoolExecutor.submit().result(timeout=)` 实现
- 重试：默认 2 次重试（共 3 次尝试），指数退避（2^attempt 秒）
- 降级：超时或异常后打印警告，重试；全部失败则抛出最后异常
- 兼容：支持 `*args` 和 `**kwargs` 透传

### 改动文件

1. `core/data_fetcher.py` — 新增 `_with_retry()`，所有 15 个 AkShare 调用 + 2 个 FRED/URL 调用已包装

### 覆盖的函数（17 个调用点）

| 函数 | 重试 | 超时 | 降级路径 |
|------|------|------|---------|
| fetch_fund_nav_from_akshare | 2次 | 45s | → 缓存中性分 |
| fetch_fund_purchase_status | 1次 | 30s | → CSV 降级 |
| fetch_us_index_from_akshare | 2次 | 45s | → yfinance → 缓存 |
| fetch_vix_from_cboe | 3次 | ∞ | → 本地 CSV 缓存 |
| fetch_fred_series | 2次 | 30s | → AkShare/yfinance 备选 |
| fetch_us10y_from_akshare | 1次 | 30s | → FRED 降级 |
| fetch_usdcny_from_akshare | 1次 | 30s | → BOC → FRED |
| fetch_usdcny_from_boc | 1次 | 30s | → FRED 降级 |
| fetch_us_etf_from_akshare | 1次 | 30s | → Stooq → yfinance |
| fetch_stooq_etf | 1次 | 30s | → yfinance 降级 |
| fetch_yfinance_ohlcv | 1次 | 45s | → 中性分 |
| fetch_global_index_from_akshare | 1次 | 30s | → yfinance 降级 |
| fetch_fund_sector_concentration | 1次 | 30s | → JSON 缓存 → 默认值 |
| fetch_fund_basic_info | 1次 | 30s | → try/except → 默认费率 |
| fetch_qdii_purity | 1次 | 30s | → JSON 缓存 → 中性分 |
| fetch_qdii_premium_from_jsl | 1次 | 20s | → 中性分 |
| fetch_ssf_holdings | 1次 | 30s | → 中性分 |

### 极端行情日行为

以 DXY 流动性冲击为例（3 日暴拉 3%）：
1. `fetch_fred_series("DTWEXBGS")` → FRED 服务器超时 → 重试 2 次（共 3 次，最多 90s）
2. 全部失败 → 降级到 `fetch_global_index_from_akshare("美元指数")` → AkShare 也慢 → 重试 1 次（30s）
3. 也失败 → 降级到 `fetch_yfinance_ohlcv("DX-Y.NYB")` → yfinance 重试 1 次（45s）
4. 全部失败 → DXY 指标使用中性分 50，其他指标继续正常计算

**最坏情况总耗时**：90 + 30 + 45 = 165s（约 3 分钟），而非无限 hang。
**正常情况**：单个成功调用 30s 内完成，无需重试。

## 验证

- `import core.data_fetcher` 成功
- `_with_retry` 单元测试：正常调用、超时、重试后成功 均通过
- `**kwargs` 透传测试通过
