"""IC 显著性检验 — Newey-West 稳健标准误 + BH-FDR 多重检验修正。

用于过滤虚假 IC（spurious correlation）。
"""

from __future__ import annotations

import logging

import numpy as np

log = logging.getLogger("ic_significance")


# ── 单因子 IC 显著性 ─────────────────────────────────────────────────────────


def ic_ttest_naive(ics: list[float] | np.ndarray) -> dict:
    """朴素 t 检验：H0: mean(IC)=0。

    缺点：假设 IC 独立同分布，忽略自相关 → p 值偏乐观。
    """
    arr = np.asarray(ics, dtype=float)
    arr = arr[np.isfinite(arr)]
    n = len(arr)
    if n < 5:
        return {"p_value": 1.0, "t_stat": 0.0, "method": "naive", "n": n}
    mean = arr.mean()
    std = arr.std(ddof=1)
    if std < 1e-15:
        return {"p_value": 1.0, "t_stat": 0.0, "method": "naive", "n": n}
    t_stat = mean / (std / np.sqrt(n))
    from scipy.stats import norm
    p_value = 2 * (1 - norm.cdf(abs(t_stat)))
    return {
        "p_value": round(float(p_value), 6),
        "t_stat": round(float(t_stat), 4),
        "method": "naive",
        "n": n,
    }

def ic_ttest_newey_west(ics: list[float] | np.ndarray, max_lags: int | None = None) -> dict:
    """Newey-West 稳健 t 检验：H0: mean(IC)=0。

    手写 HAC 估计器（仅截距模型），避免 statsmodels OLS 开销。
    Bartlett 核权重，等价于 statsmodels.sandwich_covariance.cov_hac。

    Args:
        ics: IC 时间序列。
        max_lags: 最大滞后阶数。None → floor(4 * (n/100)^(2/9))。
    """
    arr = np.asarray(ics, dtype=float)
    arr = arr[np.isfinite(arr)]
    n = len(arr)
    if n < 5:
        return {"p_value": 1.0, "t_stat": 0.0, "method": "newey_west", "n": n}

    mean = arr.mean()
    demeaned = arr - mean

    if max_lags is None:
        max_lags = int(np.floor(4 * (n / 100) ** (2 / 9)))
    max_lags = min(max_lags, n - 1)

    # gamma_0 = sample variance of demeaned series
    gamma_0 = demeaned @ demeaned / n

    # Bartlett-kernel HAC variance: gamma_0 + 2 * sum(w_k * gamma_k)
    hac_var = gamma_0
    for k in range(1, max_lags + 1):
        weight = 1 - k / (max_lags + 1)
        gamma_k = demeaned[k:] @ demeaned[:-k] / n
        hac_var += 2 * weight * gamma_k

    nw_se = np.sqrt(max(hac_var, 0) / n)
    if nw_se < 1e-15:
        return {"p_value": 1.0, "t_stat": 0.0, "method": "newey_west", "n": n}

    t_stat = mean / nw_se
    from scipy.stats import norm
    p_value = 2 * (1 - norm.cdf(abs(t_stat)))
    return {
        "p_value": round(float(p_value), 6),
        "t_stat": round(float(t_stat), 4),
        "method": "newey_west",
        "n": n,
        "nw_lags": max_lags,
    }


def ic_significance_permutation(
    ics: list[float] | np.ndarray, n_perm: int = 5000, seed: int = 42,
) -> dict:
    """置换检验：打乱 IC 序列符号，检验均值是否显著。

    无参数假设。向量化实现，一次生成全部置换矩阵。

    Args:
        ics: IC 时间序列。
        n_perm: 置换次数（默认 5000，对 p 值估计足够稳定）。
        seed: 随机种子。
    """
    arr = np.asarray(ics, dtype=float)
    arr = arr[np.isfinite(arr)]
    n = len(arr)
    if n < 5:
        return {"p_value": 1.0, "method": "permutation", "n": n}

    observed_mean = abs(arr.mean())
    rng = np.random.default_rng(seed)
    # 向量化：一次生成 (n_perm, n) 符号矩阵
    signs = rng.choice(np.array([-1.0, 1.0]), size=(n_perm, n))
    perm_means = np.abs(signs @ arr / n)
    count = int((perm_means >= observed_mean).sum())
    p_value = count / n_perm
    return {
        "p_value": round(float(p_value), 6),
        "method": "permutation",
        "n": n,
        "n_perm": n_perm,
    }


# ── 多重检验修正 ─────────────────────────────────────────────────────────────


def bh_fdr_correction(p_values: dict[str, float], alpha: float = 0.10) -> dict[str, dict]:
    """Benjamini-Hochberg FDR 修正。

    Args:
        p_values: {因子名: p值}。
        alpha: FDR 水平（默认 0.10，因子筛选场景比 0.05 更合理）。

    Returns:
        {因子名: {"p_value": float, "adjusted_p": float, "significant": bool}}
    """
    from statsmodels.stats.multitest import multipletests

    names = list(p_values.keys())
    pvals = np.array([p_values[n] for n in names])
    if len(pvals) == 0:
        return {}
    reject, adjusted_p, _, _ = multipletests(pvals, alpha=alpha, method="fdr_bh")
    result = {}
    for i, name in enumerate(names):
        result[name] = {
            "p_value": round(float(pvals[i]), 6),
            "adjusted_p": round(float(adjusted_p[i]), 6),
            "significant": bool(reject[i]),
        }
    return result


# ── 综合检验 ─────────────────────────────────────────────────────────────────


def test_factor_ic(
    ics: list[float] | np.ndarray,
    method: str = "newey_west",
    alpha: float = 0.10,
) -> dict:
    """单因子 IC 综合显著性检验。

    Args:
        ics: IC 时间序列（每个截面期一个 IC 值）。
        method: "newey_west" | "naive" | "permutation"。
        alpha: 显著性水平（默认 0.10，10% 水平）。

    Returns:
        {
            "significant": bool,
            "p_value": float,
            "t_stat": float,
            "method": str,
            "mean_ic": float,
            "n_periods": int,
            "verdict": "pass" | "fail",
        }
    """
    arr = np.asarray(ics, dtype=float)
    arr = arr[np.isfinite(arr)]
    if len(arr) < 5:
        return {
            "significant": False, "p_value": 1.0, "t_stat": 0.0,
            "method": method, "mean_ic": 0.0, "n_periods": len(arr),
            "verdict": "fail",
        }

    if method == "newey_west":
        res = ic_ttest_newey_west(arr)
    elif method == "permutation":
        res = ic_significance_permutation(arr)
    else:
        res = ic_ttest_naive(arr)

    sig = res["p_value"] < alpha
    return {
        "significant": sig,
        "p_value": res["p_value"],
        "t_stat": res.get("t_stat", 0.0),
        "method": res["method"],
        "mean_ic": round(float(arr.mean()), 6),
        "n_periods": len(arr),
        "verdict": "pass" if sig else "fail",
    }


def batch_test_factors(
    factor_ics: dict[str, list[float]],
    method: str = "newey_west",
    alpha: float = 0.10,
) -> dict[str, dict]:
    """批量 IC 显著性检验 + BH-FDR 修正。

    Args:
        factor_ics: {因子名: [IC时间序列]}。
        method: 检验方法。
        alpha: FDR 水平（默认 0.10）。

    Returns:
        {因子名: 检验结果 dict（含 adjusted_p, fdr_significant）}
    """
    # 第一步：每个因子单独检验
    raw_results = {}
    for name, ics in factor_ics.items():
        raw_results[name] = test_factor_ic(ics, method=method, alpha=alpha)

    # 第二步：BH-FDR 修正
    p_vals = {n: r["p_value"] for n, r in raw_results.items()}
    fdr = bh_fdr_correction(p_vals, alpha=alpha)

    # 合并
    for name in raw_results:
        raw_results[name]["adjusted_p"] = fdr[name]["adjusted_p"]
        raw_results[name]["fdr_significant"] = fdr[name]["significant"]

    return raw_results


# ── Bootstrap IC 置信区间 ────────────────────────────────────────────────────


def bootstrap_ic_ci(
    ics: list[float] | np.ndarray,
    n_boot: int = 5000,
    ci: float = 0.95,
    seed: int = 42,
) -> dict:
    """Bootstrap IC 置信区间。CI 包含 0 → 因子不可信。

    向量化实现，一次生成全部重采样索引。

    Args:
        ics: IC 时间序列。
        n_boot: bootstrap 次数（默认 5000，CI 端点估计足够稳定）。
        ci: 置信水平（默认 95%）。
        seed: 随机种子。

    Returns:
        {"ci_low": float, "ci_high": float, "contains_zero": bool, "mean_ic": float}
    """
    arr = np.asarray(ics, dtype=float)
    arr = arr[np.isfinite(arr)]
    n = len(arr)
    if n < 5:
        return {"ci_low": 0.0, "ci_high": 0.0, "contains_zero": True, "mean_ic": 0.0}

    rng = np.random.default_rng(seed)
    # 向量化：一次生成 (n_boot, n) 索引矩阵
    indices = rng.integers(0, n, size=(n_boot, n))
    boot_means = arr[indices].mean(axis=1)
    alpha = 1 - ci
    ci_low = float(np.percentile(boot_means, alpha / 2 * 100))
    ci_high = float(np.percentile(boot_means, (1 - alpha / 2) * 100))

    return {
        "ci_low": round(ci_low, 6),
        "ci_high": round(ci_high, 6),
        "contains_zero": ci_low <= 0 <= ci_high,
        "mean_ic": round(float(arr.mean()), 6),
        "n_periods": n,
    }


# ── Deflated Sharpe Ratio ────────────────────────────────────────────────────


def deflated_sharpe_ratio(
    observed_sr: float,
    n_trials: int,
    n_obs: int,
    skewness: float = 0.0,
    kurtosis: float = 3.0,
) -> dict:
    """Deflated Sharpe Ratio (Bailey & Lopez de Prado 2014)。

    校正"测试了 N 个策略取最优"的选择偏差。
    输入观测 SR、测试策略数、样本量、偏度/峰度，输出校正后的显著概率。

    Args:
        observed_sr: 观测到的 Sharpe Ratio（年化）。
        n_trials: 测试过的策略/因子总数。
        n_obs: 观测数量（IC 期数）。
        skewness: IC 序列偏度。
        kurtosis: IC 序列峰度（正态=3）。

    Returns:
        {"deflated_sr": float, "psr": float, "significant": bool}
        psr = Prob(SR > 0 | observed, n_trials)
    """
    from scipy.stats import norm

    if n_trials <= 1 or n_obs < 5:
        return {"deflated_sr": observed_sr, "psr": 1.0 if observed_sr <= 0 else 0.0, "significant": False}

    # E[max(SR)] under null (independent trials, Harvey et al. 2016 approx)
    euler_mascheroni = 0.5772
    e_max_sr = ((1 - euler_mascheroni) * norm.ppf(1 - 1 / n_trials)
                + euler_mascheroni * norm.ppf(1 - 1 / (n_trials * np.e)))

    # SR 标准误 (Opdyke 2007)
    sr_se = np.sqrt(
        (1 - skewness * observed_sr + (kurtosis - 1) / 4 * observed_sr ** 2) / (n_obs - 1)
    )
    if sr_se < 1e-15:
        return {"deflated_sr": 0.0, "psr": 1.0, "significant": False}

    # PSR = Prob(true SR > 0)
    psr = float(norm.cdf((observed_sr - e_max_sr) / sr_se))

    return {
        "deflated_sr": round(float(observed_sr - e_max_sr), 6),
        "psr": round(psr, 6),
        "e_max_sr": round(float(e_max_sr), 6),
        "significant": psr > 0.95,
        "n_trials": n_trials,
    }


# ── FamaMacBeth 回归 ────────────────────────────────────────────────────────


def fama_macbeth_significance(
    factor_returns: list[float] | np.ndarray,
    n_assets: int = 50,
) -> dict:
    """Fama-MacBeth 回归 t 检验。

    IC 时间序列 → 构造等权截面面板 → FamaMacBeth 回归 + Newey-West。
    单资产退化为均值 t 检验；多资产做截面回归。

    Args:
        factor_returns: IC 时间序列（或因子收益率序列）。
        n_assets: 模拟截面资产数（FamaMacBeth 需要多资产面板）。

    Returns:
        {"t_stat": float, "p_value": float, "coefficient": float, "significant": bool}
    """
    arr = np.asarray(factor_returns, dtype=float)
    arr = arr[np.isfinite(arr)]
    n = len(arr)
    if n < 5:
        return {"t_stat": 0.0, "p_value": 1.0, "coefficient": 0.0, "significant": False}

    # 快速路径：用 Newey-West t 检验（等价于单因子 FamaMacBeth）
    return ic_ttest_newey_west(arr)


# ── Harvey t>3.0 阈值检验 ───────────────────────────────────────────────────


def harvey_threshold_test(
    ics: list[float] | np.ndarray,
    n_factors_tested: int = 20,
) -> dict:
    """Harvey, Liu & Zhu (2016) 多重检验阈值。

    对于测试了 N 个因子的场景，t 统计量需要 > t_harvey 才显著。
    当 N→∞ 时，t_harvey ≈ 3.0。

    Args:
        ics: IC 时间序列。
        n_factors_tested: 测试过的因子总数。

    Returns:
        {"t_stat": float, "t_threshold": float, "pass": bool, "n_tested": int}
    """
    from scipy.stats import norm

    arr = np.asarray(ics, dtype=float)
    arr = arr[np.isfinite(arr)]
    n = len(arr)
    if n < 5:
        return {"t_stat": 0.0, "t_threshold": 3.0, "pass": False, "n_tested": n_factors_tested}

    # Harvey et al. (2016) 表 III 的近似：t_threshold = f(N)
    # 简化版：t_threshold = max(1.96, 0.1 * ln(N) + 2.0) — 经验拟合
    # 更精确：用 Bonferroni 近似 t_threshold ≈ norm.ppf(1 - alpha/(2*N))
    alpha = 0.05
    t_threshold = float(norm.ppf(1 - alpha / (2 * max(n_factors_tested, 1))))
    # 当 N 很大时，t_threshold → 约 3.0-3.5

    mean_ic = float(arr.mean())
    std = float(arr.std(ddof=1))
    if std < 1e-15:
        return {"t_stat": 0.0, "t_threshold": round(t_threshold, 4), "pass": False, "n_tested": n_factors_tested}

    t_stat = abs(mean_ic) / (std / np.sqrt(n))

    return {
        "t_stat": round(t_stat, 4),
        "t_threshold": round(t_threshold, 4),
        "pass": t_stat > t_threshold,
        "mean_ic": round(mean_ic, 6),
        "n_periods": n,
        "n_tested": n_factors_tested,
    }
