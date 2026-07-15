"""因子面板缓存 — 避免每次 IC 检验重算因子值。

存储格式: 每个因子一个 .npy 文件 (funds×dates), 独立读写，加删零成本。
"""

from __future__ import annotations

import gc
import logging
import os
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

log = logging.getLogger("factor_cache")

DATA = Path("data")
CACHE_DIR = DATA / "factor" / "cache"
INDEX_PATH = CACHE_DIR / "_index.json"
# 旧格式（迁移用）
OLD_NPZ = DATA / "factor" / "panel_cache.npz"
OLD_META = DATA / "factor" / "panel_cache_meta.json"

JSON_SOURCES = {
    "policy": DATA / "factor" / "policy",
    "heat": DATA / "factor" / "heat",
    "momentum": DATA / "factor" / "momentum",
    "market": DATA / "factor" / "market",
}


class FactorPanelCache:
    """因子面板缓存管理器。

    存储: 每个因子一个 .npy 文件 (funds×dates), 加删因子 = 文件操作。
    内存: 3D 数组 (funds×dates×factors), numpy.ix_ 快速切片。
    """

    def __init__(self) -> None:
        self._data: np.ndarray | None = None
        self._funds: np.ndarray = np.array([], dtype=object)
        self._dates: np.ndarray = np.array([], dtype=object)
        self._factors: np.ndarray = np.array([], dtype=object)
        self._meta: dict[str, dict] = {}
        self._built_at: float = 0.0

    # ── 持久化 ─────────────────────────────────────────────────────────────

    def save(self) -> None:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        fund_list = [str(f) for f in self._funds]
        date_list = [str(d) for d in self._dates]
        for k, fn in enumerate(self._factors):
            arr = self._data[:, :, k] if self._data is not None else np.array([])
            np.save(CACHE_DIR / f"{_safe_filename(fn)}.npy", arr)
        import json
        index = {
            "funds": fund_list,
            "dates": date_list,
            "factors": {str(f): self._meta.get(str(f), {}) for f in self._factors},
            "built_at": self._built_at,
        }
        INDEX_PATH.write_text(json.dumps(index, ensure_ascii=False, indent=2), "utf-8")
        log.info("缓存保存: %d 因子, %.1fs", len(self._factors), time.time() - t0)

    def migrate_from_npz(self) -> bool:
        """将旧 panel_cache.npz 迁移到新 per-factor 格式。"""
        if not OLD_NPZ.exists():
            return False
        try:
            t0 = time.time()
            npz = np.load(OLD_NPZ, allow_pickle=True)
            data = npz["data"]
            funds = [str(f) for f in npz["funds"]]
            dates = [str(d) for d in npz["dates"]]
            factors = [str(f) for f in npz["factors"]]
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            for k, fn in enumerate(factors):
                np.save(CACHE_DIR / f"{_safe_filename(fn)}.npy", data[:, :, k])
            import json
            meta = {}
            if OLD_META.exists():
                old_meta = json.loads(OLD_META.read_text("utf-8"))
                meta = old_meta.get("factors", {})
            index = {
                "funds": funds,
                "dates": dates,
                "factors": {fn: meta.get(fn, {}) for fn in factors},
                "built_at": time.time(),
            }
            INDEX_PATH.write_text(json.dumps(index, ensure_ascii=False, indent=2), "utf-8")
            self._funds = np.array(funds, dtype=object)
            self._dates = np.array(dates, dtype=object)
            self._factors = np.array(factors, dtype=object)
            self._data = data
            self._meta = index["factors"]
            self._built_at = index["built_at"]
            log.info("迁移完成: %d 因子, %.1fs", len(factors), time.time() - t0)
            return True
        except Exception as e:
            log.warning("迁移失败: %s", e)
            return False

    def load(self) -> bool:
        # 迁移旧格式
        if OLD_NPZ.exists() and not INDEX_PATH.exists():
            if self.migrate_from_npz():
                return True
        if not INDEX_PATH.exists():
            return False
        if not self._load_index():
            return False
        try:
            t0 = time.time()
            n_funds = len(self._funds)
            n_dates = len(self._dates)
            factor_list = [str(f) for f in self._factors]
            data = np.empty((n_funds, n_dates, len(factor_list)), dtype=np.float64)
            for k, fn in enumerate(factor_list):
                arr = np.load(CACHE_DIR / f"{_safe_filename(fn)}.npy")
                data[:, :, k] = arr
            self._data = data
            log.info("缓存加载: %d 因子, %.1fs", len(factor_list), time.time() - t0)
            return True
        except Exception as e:
            log.warning("缓存加载失败: %s", e)
            self._data = None
            return False

    def _load_index(self) -> bool:
        try:
            import json
            index = json.loads(INDEX_PATH.read_text("utf-8"))
            self._funds = np.array(index.get("funds", []), dtype=object)
            self._dates = np.array(index.get("dates", []), dtype=object)
            factor_info = index.get("factors", {})
            self._factors = np.array(sorted(factor_info.keys()), dtype=object)
            self._meta = factor_info
            self._built_at = index.get("built_at", 0.0)
            return len(self._factors) > 0
        except Exception as e:
            log.warning("索引加载失败: %s", e)
            return False

    # ── 构建 ──────────────────────────────────────────────────────────────

    _FLUSH_EVERY = 20

    def build(
        self,
        factor_names: list[str] | None = None,
        max_funds: int = 100,
        sources: list[str] | None = None,
        callback: callable = None,
        incremental: bool = True,
    ) -> dict:
        t0 = time.time()
        cb = callback or (lambda m: None)

        cached_factors: set[str] = set()
        if incremental and INDEX_PATH.exists():
            if not self.load():
                self.clear()
            if sources is None or "tsfresh" in sources:
                # 旧缓存可能含有全历史静态 tsfresh 面板，不能增量复用。
                stale_tsfresh = [str(f) for f in self._factors if str(f).startswith("tsf_")]
                if stale_tsfresh:
                    self.remove_factors(stale_tsfresh)
            cached_factors = set(self._factors)
            if factor_names:
                need = set(factor_names) - cached_factors
                cb(f"增量模式: {len(cached_factors)} 已缓存, 需计算 {len(need)} 个")
            else:
                cb(f"增量模式: {len(cached_factors)} 个因子已缓存")

        cb("加载 NAV 数据...")
        nav_data = self._load_nav_data(max_funds=max_funds)
        n_funds = len(nav_data)

        frames = {c: df.set_index("date")["nav"] for c, df in nav_data.items()}
        nav_wide = pd.DataFrame(frames).sort_index().ffill()

        from core.ic_engine import build_monthly_dates
        monthly_dates = build_monthly_dates(nav_wide, min_nav=252)
        n_dates = len(monthly_dates)
        date_strs = [str(dt) for dt in monthly_dates]
        fund_codes = sorted(nav_data.keys())

        cb(f"基金: {n_funds}, 月截面: {n_dates}")

        if cached_factors:
            axes_match = (
                [str(f) for f in self._funds] == fund_codes
                and [str(d) for d in self._dates] == date_strs
            )
            if not axes_match:
                if factor_names is not None:
                    raise ValueError("factor cache axes changed; run a full cache rebuild")
                cb("缓存轴已变化，执行完整重建")
                cached_factors = set()
                self._data = None
                self._funds = np.array([], dtype=object)
                self._dates = np.array([], dtype=object)
                self._factors = np.array([], dtype=object)
                self._meta = {}

        if factor_names:
            need = set(factor_names) - cached_factors
            if not need:
                cb(f"所有 {len(factor_names)} 个因子已在兼容缓存中，跳过")
                return {
                    "n_factors": len(self._factors),
                    "n_dates": len(self._dates),
                    "n_funds": len(self._funds),
                    "elapsed": 0.0,
                    "skipped": len(factor_names),
                    "computed": 0,
                }

        panels: dict[str, np.ndarray] = {}
        _new_meta: dict[str, dict] = {}
        all_sources = sources is None
        src_set = set(sources) if sources else set()
        batch_count = 0
        _tmp_path = CACHE_DIR / "_interim.npz"

        def _flush_if_needed():
            nonlocal batch_count
            batch_count += 1
            if batch_count >= self._FLUSH_EVERY and panels:
                _save_interim(_tmp_path, panels, fund_codes, date_strs)
                panels.clear()
                batch_count = 0

        # NAV 因子
        if all_sources or "nav" in src_set:
            cb("计算 NAV 因子面板...")
            from core.ic_engine import build_nav_factor_panels
            nav_panels, direction_map = build_nav_factor_panels(nav_data, monthly_dates, callback=cb)
            kept = 0
            for fname in list(nav_panels.keys()):
                if fname in cached_factors:
                    del nav_panels[fname]
                    continue
                if factor_names and fname not in factor_names:
                    del nav_panels[fname]
                    continue
                arr = _panel_to_array(nav_panels[fname], fund_codes, date_strs)
                del nav_panels[fname]
                panels[fname] = arr
                # No real publication/available evidence: do not invent chronology.
                _new_meta[fname] = {
                    "source": "nav",
                    "chronology_status": "not_established",
                }
                kept += 1
                _flush_if_needed()
            del nav_panels, direction_map
            gc.collect()
            cb(f"NAV 因子: {kept}")

        # tsfresh 因子
        # 全历史静态 tsfresh 没有 as-of 快照，禁止写入历史面板缓存。
        if all_sources or "tsfresh" in src_set:
            cb("跳过 tsfresh：缺少按月 as-of 特征快照")

        if all_sources or any(s in src_set for s in JSON_SOURCES):
            log.info("跳过 JSON 因子 (policy/heat/momentum/market) — 市场级别，无法做截面IC")

        # 从临时文件读回；临时 checkpoint 的基金/日期轴必须完全一致。
        interim_payload = _load_interim(_tmp_path, fund_codes, date_strs)
        if interim_payload is not None:
            prev_factors, interim_data = interim_payload
            for i, fn in enumerate(prev_factors):
                if fn not in panels:
                    panels[fn] = interim_data[:, :, i].copy()
            _tmp_path.unlink(missing_ok=True)
            del interim_data, prev_factors
            gc.collect()

        computed = len(panels)
        skipped = 0

        if panels:
            factor_list = sorted(panels.keys())
            data = np.empty((n_funds, n_dates, len(factor_list)), dtype=np.float64)
            for i, fn in enumerate(factor_list):
                data[:, :, i] = panels[fn]

            if incremental and cached_factors:
                data, factor_list, skipped = self._merge_incremental(
                    data, factor_list, fund_codes, date_strs,
                )
                old_meta = self._meta.copy()
                self._data = data
                self._funds = np.array(fund_codes, dtype=object)
                self._dates = np.array(date_strs, dtype=object)
                self._factors = np.array(factor_list, dtype=object)
                self._meta = {**old_meta, **_new_meta}
            else:
                self._data = data
                self._funds = np.array(fund_codes, dtype=object)
                self._dates = np.array(date_strs, dtype=object)
                self._factors = np.array(factor_list, dtype=object)
                self._meta = {**self._meta, **_new_meta}
        elif incremental and cached_factors:
            skipped = len(cached_factors)
            self._meta = {**self._meta, **_new_meta}
        else:
            self._data = np.empty((0, 0, 0), dtype=np.float64)
            self._funds = np.array([], dtype=object)
            self._dates = np.array([], dtype=object)
            self._factors = np.array([], dtype=object)
            self._meta = _new_meta

        self._built_at = time.time()
        self._meta["__max_funds"] = max_funds
        self.save()
        elapsed = time.time() - t0
        cb(f"完成: {len(self._factors)} 因子 (新算 {computed}, 跳过 {skipped}), {elapsed:.1f}s")
        return {
            "n_factors": len(self._factors),
            "n_dates": len(self._dates),
            "n_funds": len(self._funds),
            "elapsed": round(elapsed, 1),
            "skipped": skipped,
            "computed": computed,
        }

    def _merge_incremental(
        self,
        new_data: np.ndarray,
        new_factors: list[str],
        new_fund_codes: list[str],
        new_date_strs: list[str],
    ) -> tuple[np.ndarray, list[str], int]:
        old_data = self._data
        old_factors = [str(f) for f in self._factors]
        old_funds = [str(f) for f in self._funds]
        old_dates = [str(d) for d in self._dates]

        new_factor_set = set(new_factors)
        kept_old = [f for f in old_factors if f not in new_factor_set]
        all_factors = sorted(kept_old + new_factors)
        skipped = len(kept_old)

        n_funds = len(new_fund_codes)
        n_dates = len(new_date_strs)
        n_total = len(all_factors)
        merged = np.full((n_funds, n_dates, n_total), np.nan, dtype=np.float64)

        for k, fn in enumerate(all_factors):
            if fn in new_factor_set:
                src_idx = new_factors.index(fn)
                merged[:, :, k] = new_data[:, :, src_idx]

        if not kept_old:
            return merged, all_factors, skipped

        axes_match = (old_funds == new_fund_codes and old_dates == new_date_strs)
        if not axes_match:
            raise ValueError("factor cache axes changed; refusing positional reuse")
        for k, fn in enumerate(all_factors):
            if fn in new_factor_set:
                continue
            old_k = old_factors.index(fn)
            if axes_match:
                merged[:, :, k] = old_data[:, :, old_k]
            else:  # guarded above; kept for type/readability
                raise ValueError("factor cache axes changed; refusing positional reuse")

        return merged, all_factors, skipped

    # ── 因子管理 ──────────────────────────────────────────────────────────

    def remove_factors(self, factor_names: list[str]) -> int:
        """删除指定因子（磁盘+内存）。返回实际删除数。"""
        removed = 0
        for fn in factor_names:
            fpath = CACHE_DIR / f"{_safe_filename(fn)}.npy"
            if fpath.exists():
                fpath.unlink()
                removed += 1
            self._meta.pop(fn, None)
        if removed > 0:
            remove_set = set(factor_names)
            keep_mask = [str(f) not in remove_set for f in self._factors]
            self._factors = self._factors[keep_mask]
            if self._data is not None:
                if any(keep_mask):
                    self._data = self._data[:, :, keep_mask]
                else:
                    self._data = None
            self.save()
            log.info("已删除 %d 个因子", removed)
        return removed

    # ── 访问 ─────────────────────────────────────────────────────────────

    def extract_panel(
        self,
        fund_codes: list[str],
        date_strs: list[str],
        factor_names: list[str],
    ) -> dict[str, dict[str, dict[str, float]]]:
        """快速提取子矩阵 → {date: {factor: {code: value}}}。"""
        if self._data is None or len(self._factors) == 0:
            return {}
        fund_idx = {str(f): i for i, f in enumerate(self._funds)}
        date_idx = {str(d): j for j, d in enumerate(self._dates)}
        factor_idx = {str(f): i for i, f in enumerate(self._factors)}
        fi = [fund_idx[c] for c in fund_codes if c in fund_idx]
        di = [date_idx[d] for d in date_strs if d in date_idx]
        ci = [factor_idx[f] for f in factor_names if f in factor_idx]
        if not fi or not di or not ci:
            return {}
        sub = self._data[np.ix_(fi, di, ci)]
        result: dict[str, dict[str, dict[str, float]]] = {}
        fund_list = [c for c in fund_codes if c in fund_idx]
        date_list = [d for d in date_strs if d in date_idx]
        factor_list = [f for f in factor_names if f in factor_idx]
        for j, dt in enumerate(date_list):
            dt_dict: dict[str, dict[str, float]] = {}
            for k, fname in enumerate(factor_list):
                col = sub[:, j, k]
                mask = ~np.isnan(col)
                if mask.any():
                    dt_dict[fname] = {fund_list[i]: float(col[i]) for i in np.where(mask)[0]}
            if dt_dict:
                result[dt] = dt_dict
        return result

    def extract_fund_factor(
        self,
        fund_codes: list[str],
        date_strs: list[str],
        factor_names: list[str],
    ) -> dict[str, dict[pd.Timestamp, dict[str, float]]]:
        """快速提取 → {code: {date: {factor: value}}}。"""
        if self._data is None or len(self._factors) == 0:
            return {}
        fund_idx = {str(f): i for i, f in enumerate(self._funds)}
        date_idx = {str(d): j for j, d in enumerate(self._dates)}
        factor_idx = {str(f): i for i, f in enumerate(self._factors)}
        fi = [fund_idx[c] for c in fund_codes if c in fund_idx]
        di = [date_idx[d] for d in date_strs if d in date_idx]
        ci = [factor_idx[f] for f in factor_names if f in factor_idx]
        if not fi or not di or not ci:
            return {}
        sub = self._data[np.ix_(fi, di, ci)]
        result: dict[str, dict[pd.Timestamp, dict[str, float]]] = {}
        fund_list = [c for c in fund_codes if c in fund_idx]
        date_list = [pd.Timestamp(d) for d in date_strs if d in date_idx]
        factor_list = [f for f in factor_names if f in factor_idx]
        for i, code in enumerate(fund_list):
            code_dict: dict[pd.Timestamp, dict[str, float]] = {}
            for j, dt in enumerate(date_list):
                row = sub[i, j, :]
                mask = ~np.isnan(row)
                if mask.any():
                    code_dict[dt] = {factor_list[k]: float(row[k]) for k in np.where(mask)[0]}
            if code_dict:
                result[code] = code_dict
        return result

    def get(self, factor_name: str) -> dict[str, dict[str, float]] | None:
        if self._data is None or len(self._factors) == 0:
            return None
        idx = np.where(self._factors == factor_name)[0]
        if len(idx) == 0:
            return None
        arr = self._data[:, :, idx[0]]
        result: dict[str, dict[str, float]] = {}
        for j, dt in enumerate(self._dates):
            fund_vals: dict[str, float] = {}
            for i, fc in enumerate(self._funds):
                v = arr[i, j]
                if not np.isnan(v):
                    fund_vals[str(fc)] = float(v)
            if fund_vals:
                result[str(dt)] = fund_vals
        return result

    def get_all(self) -> dict[str, dict[str, dict[str, float]]]:
        if self._data is None or len(self._factors) == 0:
            return {}
        result: dict[str, dict[str, dict[str, float]]] = {}
        for k, fn in enumerate(self._factors):
            panel: dict[str, dict[str, float]] = {}
            for j, dt in enumerate(self._dates):
                fund_vals: dict[str, float] = {}
                for i, fc in enumerate(self._funds):
                    v = self._data[i, j, k]
                    if not np.isnan(v):
                        fund_vals[str(fc)] = float(v)
                if fund_vals:
                    panel[str(dt)] = fund_vals
            result[str(fn)] = panel
        return result

    def get_factor_metadata(self, factor_name: str) -> dict | None:
        """Read-only factor metadata from the index JSON (shallow copy).

        Returns None when the factor is unknown. Empty dict when the factor
        exists but has no metadata entry. Does not invent valuation /
        publication / available / computation dates from panel keys, built_at,
        filenames, or mtimes. Nested `snapshots` maps are shallow-copied one
        level so callers cannot mutate the cache index in place.
        """
        key = str(factor_name)
        known = {str(f) for f in self._factors}
        if key not in known and key not in self._meta:
            return None
        meta = self._meta.get(key)
        if not isinstance(meta, dict):
            return {}
        out = dict(meta)
        snaps = out.get("snapshots")
        if isinstance(snaps, dict):
            out["snapshots"] = {
                str(sk): dict(sv) if isinstance(sv, dict) else sv
                for sk, sv in snaps.items()
            }
        return out

    def list_factors(self) -> list[str]:
        return [str(f) for f in self._factors]

    def info(self) -> dict:
        n_factors = len(self._factors)
        n_dates = len(self._dates)
        n_funds = len(self._funds)
        return {
            "n_factors": n_factors,
            "n_dates": n_dates,
            "n_funds": n_funds,
            "built_at": self._built_at,
            "built_at_str": datetime.fromtimestamp(self._built_at).strftime("%Y-%m-%d %H:%M") if self._built_at else "",
            "is_stale": self.is_stale(),
            "sources": self._source_summary(),
            "max_funds": self._meta.get("__max_funds", 100),
        }

    def clear(self) -> None:
        self._data = None
        self._funds = np.array([], dtype=object)
        self._dates = np.array([], dtype=object)
        self._factors = np.array([], dtype=object)
        self._meta = {}
        self._built_at = 0.0
        if CACHE_DIR.exists():
            import shutil
            shutil.rmtree(CACHE_DIR)
        log.info("缓存已清空")

    def is_stale(self, max_age_hours: int = 24) -> bool:
        if not self._built_at:
            return True
        return (time.time() - self._built_at) > max_age_hours * 3600

    # ── 内部加载 ─────────────────────────────────────────────────────────

    def _load_nav_data(self, min_len: int = 60, max_funds: int = 0) -> dict[str, pd.DataFrame]:
        from core.factor_utils import load_nav_data
        return load_nav_data(min_len=min_len, max_funds=max_funds)

    def _load_tsfresh(
        self,
        monthly_dates: list[pd.Timestamp],
        factor_names: list[str] | None,
        n_funds: int,
        fund_codes: list[str],
        date_strs: list[str],
        panels: dict[str, np.ndarray],
        flush_cb: callable = None,
        skip: set[str] | None = None,
        meta_out: dict[str, dict] | None = None,
    ) -> int:
        tsfresh_csv = DATA / "factor" / "tsfresh" / "tsfresh_features.csv"
        if not tsfresh_csv.exists():
            return 0
        tsf_df = pd.read_csv(tsfresh_csv, index_col=0)
        tsf_df.index = tsf_df.index.astype(str).str.zfill(6)

        tsf_dirs: dict[str, int] = {}
        tsfresh_reg = DATA / "factor" / "tsfresh" / "tsfresh_registry.json"
        if tsfresh_reg.exists():
            import json
            reg = json.loads(tsfresh_reg.read_text("utf-8"))
            for fn, fi in reg.get("factors", {}).items():
                tsf_dirs[fn] = fi.get("direction", 1)

        n_dates = len(date_strs)
        count = 0
        for col in tsf_df.columns:
            if skip and col in skip:
                continue
            if factor_names and col not in factor_names:
                continue
            series = tsf_df[col].dropna()
            if len(series) < 30:
                continue
            vals = series.reindex(fund_codes).to_numpy(dtype=np.float64)
            arr = np.broadcast_to(vals[:, np.newaxis], (len(fund_codes), n_dates)).copy()
            panels[col] = arr
            meta = {
                "source": "tsfresh",
                "direction": tsf_dirs.get(col, 1),
                # Static full-history tsfresh has no established snapshot chronology.
                "chronology_status": "not_established",
            }
            if meta_out is not None:
                meta_out[col] = meta
            count += 1
            if flush_cb:
                flush_cb()
        del tsf_df
        return count

    def _source_summary(self) -> dict[str, int]:
        summary: dict[str, int] = {}
        for meta in self._meta.values():
            if not isinstance(meta, dict):
                continue
            src = meta.get("source", "unknown")
            summary[src] = summary.get(src, 0) + 1
        return summary


# ── 辅助函数 ──────────────────────────────────────────────────────────────

def _safe_filename(name: str) -> str:
    """将因子名转为合法 Windows 文件名。"""
    for ch in '<>:"/\\|?*':
        name = name.replace(ch, '_')
    return name


def _panel_to_array(
    panel: dict, fund_codes: list[str], date_strs: list[str]
) -> np.ndarray:
    """将 {date: {fund: value}} 转为 (n_funds, n_dates) numpy 数组。"""
    panel_str = {str(k): v for k, v in panel.items()}
    df = pd.DataFrame(panel_str).T.reindex(index=date_strs, columns=fund_codes)
    return df.to_numpy(dtype=np.float64, na_value=np.nan).T


def _load_interim(
    path: Path,
    fund_codes: list[str],
    date_strs: list[str],
) -> tuple[list[str], np.ndarray] | None:
    """Load an interim checkpoint only when its labels and shape are exact."""
    if not path.exists():
        return None
    try:
        with np.load(path, allow_pickle=True) as old:
            required = {"data", "funds", "dates", "factors"}
            if not required.issubset(set(old.files)):
                raise ValueError("legacy interim is missing axes")
            old_funds = [str(value) for value in old["funds"]]
            old_dates = [str(value) for value in old["dates"]]
            old_factors = [str(value) for value in old["factors"]]
            old_data = np.asarray(old["data"])
            expected_shape = (len(old_funds), len(old_dates), len(old_factors))
            if old_funds != list(fund_codes) or old_dates != list(date_strs):
                raise ValueError("interim axes differ from current build")
            if old_data.shape != expected_shape:
                raise ValueError("interim data shape does not match axes")
            return old_factors, old_data.copy()
    except Exception as exc:
        log.warning("discarding incompatible interim cache %s: %s", path, exc)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            log.warning("unable to remove incompatible interim cache %s", path)
        return None


def _save_interim(
    path: Path, panels: dict[str, np.ndarray],
    fund_codes: list[str], date_strs: list[str],
) -> None:
    """将临时因子 dict 保存为 .npz, 释放内存。累计模式: 与已有临时文件合并。"""
    loaded = _load_interim(path, fund_codes, date_strs)
    old_factors, old_data = loaded if loaded is not None else ([], None)

    all_factor_set = set(old_factors) | set(panels.keys())
    factor_list = sorted(all_factor_set)
    if not factor_list:
        return

    n_funds = len(fund_codes)
    n_dates = len(date_strs)
    data = np.empty((n_funds, n_dates, len(factor_list)), dtype=np.float64)

    old_idx = {fn: i for i, fn in enumerate(old_factors)}
    for i, fn in enumerate(factor_list):
        if fn in panels:
            data[:, :, i] = panels[fn]
        elif fn in old_idx:
            data[:, :, i] = old_data[:, :, old_idx[fn]]
        else:
            data[:, :, i] = np.nan

    if old_data is not None:
        try:
            del old_data
            gc.collect()
        except Exception:
            pass
    tmp_base = path.parent / "_interim_write"
    np.savez_compressed(
        tmp_base, data=data,
        funds=np.array(fund_codes, dtype=object),
        dates=np.array(date_strs, dtype=object),
        factors=np.array(factor_list, dtype=object),
    )
    tmp_npz = tmp_base.with_suffix(".npz")
    import shutil
    shutil.move(str(tmp_npz), str(path))
    log.info("临时 flush: %d 因子 (累计) -> %s", len(factor_list), path.name)


# ── 全局单例 ─────────────────────────────────────────────────────────────

_cache: FactorPanelCache | None = None


def get_cache() -> FactorPanelCache:
    global _cache
    if _cache is None:
        _cache = FactorPanelCache()
        _cache.load()
    return _cache


def reset_cache() -> None:
    """Drop the loaded singleton so the next caller reloads the cache index."""
    global _cache
    _cache = None
