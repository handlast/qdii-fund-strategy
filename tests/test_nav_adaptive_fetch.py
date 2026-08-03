from collections import Counter

import pandas as pd

import core.data_fetcher as data_fetcher
from core.data_fetcher import NavFetchOutcome, run_adaptive_nav_fetch


def test_clean_batches_ramp_from_eight_to_twelve_to_sixteen(monkeypatch) -> None:
    workers_used: list[int] = []
    real_executor = data_fetcher.ThreadPoolExecutor

    class RecordingExecutor:
        def __init__(self, max_workers: int, **kwargs: object) -> None:
            workers_used.append(max_workers)
            self._inner = real_executor(max_workers=max_workers, **kwargs)

        def __enter__(self):
            self._inner.__enter__()
            return self

        def __exit__(self, exc_type, exc, tb):
            return self._inner.__exit__(exc_type, exc, tb)

        def submit(self, *args, **kwargs):
            return self._inner.submit(*args, **kwargs)

    monkeypatch.setattr(data_fetcher, "ThreadPoolExecutor", RecordingExecutor)

    successful, failed = run_adaptive_nav_fetch(
        list(range(72)),
        lambda item: True,
        max_workers=8,
        max_workers_cap=16,
        retry_rounds=0,
    )

    assert len(successful) == 72
    assert failed == []
    assert workers_used == [8, 8, 12, 12, 16, 16]


def test_temporary_429_downgrades_and_retries_only_that_item(monkeypatch) -> None:
    attempts: Counter[str] = Counter()
    workers_used: list[int] = []
    real_executor = data_fetcher.ThreadPoolExecutor

    class Http429Error(RuntimeError):
        status = 429

    class RecordingExecutor:
        def __init__(self, max_workers: int, **kwargs: object) -> None:
            workers_used.append(max_workers)
            self._inner = real_executor(max_workers=max_workers, **kwargs)

        def __enter__(self):
            self._inner.__enter__()
            return self

        def __exit__(self, exc_type, exc, tb):
            return self._inner.__exit__(exc_type, exc, tb)

        def submit(self, *args, **kwargs):
            return self._inner.submit(*args, **kwargs)

    def fetch(item: str) -> bool:
        attempts[item] += 1
        if item == "retry" and attempts[item] == 1:
            raise Http429Error("rate limited")
        return True

    monkeypatch.setattr(data_fetcher, "ThreadPoolExecutor", RecordingExecutor)
    monkeypatch.setattr(data_fetcher.time, "sleep", lambda _: None)

    successful, failed = run_adaptive_nav_fetch(
        ["retry", *[f"ok-{index}" for index in range(7)]],
        fetch,
        max_workers=8,
        max_workers_cap=16,
        retry_rounds=1,
    )

    assert set(successful) == {
        "retry",
        *[f"ok-{index}" for index in range(7)],
    }
    assert failed == []
    assert attempts["retry"] == 2
    assert workers_used == [8, 4]


def test_deterministic_short_history_is_not_retried() -> None:
    attempts: Counter[str] = Counter()

    def fetch(item: str) -> NavFetchOutcome | bool:
        attempts[item] += 1
        if item == "short":
            return NavFetchOutcome(error=ValueError("history too short"))
        return True

    successful, failed = run_adaptive_nav_fetch(
        ["short", "ok"],
        fetch,
        max_workers=2,
        max_workers_cap=2,
        retry_rounds=2,
    )

    assert successful == ["ok"]
    assert failed == ["short"]
    assert attempts["short"] == 1


def test_http_status_text_is_classified_as_temporary() -> None:
    assert data_fetcher.is_temporary_nav_error(RuntimeError("HTTP 503")) is True
    assert data_fetcher.is_temporary_nav_error(RuntimeError("429")) is True
    assert data_fetcher.is_temporary_nav_error(ValueError("missing NAV field")) is False


def test_build_universe_deduplicates_codes_and_skips_valid_cache(tmp_path, monkeypatch) -> None:
    import scripts.build_universe as build_universe

    monkeypatch.setattr(build_universe, "NAV_DIR", tmp_path)
    monkeypatch.setattr(build_universe, "MIN_DAYS", 2)
    pd.DataFrame(
        {"date": ["2024-01-01", "2024-01-02"], "nav": [1.0, 1.1]}
    ).to_csv(tmp_path / "000001.csv", index=False)

    fetched: list[str] = []

    def fake_fetch(code: str, *, source_metadata=None) -> bool:
        fetched.append(code)
        return True

    monkeypatch.setattr(build_universe, "fetch_nav", fake_fetch)

    total = build_universe.bulk_fetch_nav(
        ["1", "000001", "000002"],
        max_workers=2,
        max_workers_cap=2,
        retry_rounds=0,
    )

    assert total == 2
    assert fetched == ["000002"]


def test_fetch_10y_writes_successes_and_does_not_retry_short_history(tmp_path, monkeypatch) -> None:
    import scripts.fetch_10y_data as fetch_10y_data

    monkeypatch.setattr(fetch_10y_data, "DATA_DIR", tmp_path)
    dates = pd.date_range("2025-01-01", periods=120, freq="D")
    frame = pd.DataFrame(
        {
            "date": dates,
            "nav": [1.0 + index / 1000 for index in range(len(dates))],
            "unit_nav": [1.0 + index / 1000 for index in range(len(dates))],
        }
    )
    attempts: Counter[str] = Counter()

    def fake_fetch(code: str, years: int = 10, *, source_metadata=None):
        attempts[code] += 1
        if code == "000002":
            if attempts[code] == 1:
                raise TimeoutError("temporary timeout")
            return frame.copy()
        if code == "000003":
            return None
        return frame.copy()

    monkeypatch.setattr(fetch_10y_data, "fetch_nav_10y", fake_fetch)
    monkeypatch.setattr(data_fetcher.time, "sleep", lambda _: None)

    data = fetch_10y_data.fetch_all_nav(
        [
            {"code": "000001"},
            {"code": "1"},
            {"code": "000002"},
            {"code": "000003"},
        ],
        max_workers=2,
        max_workers_cap=2,
        retry_rounds=1,
    )

    assert set(data) == {"000001", "000002"}
    assert attempts["000001"] == 1
    assert attempts["000002"] == 2
    assert attempts["000003"] == 1
    assert (tmp_path / "nav" / "000001.csv").is_file()
    assert (tmp_path / "nav" / "000001.metadata.json").is_file()
