from __future__ import annotations

import time

import pytest

from core.data_fetcher import _with_retry


def test_with_retry_timeout_returns_before_worker_finishes() -> None:
    started = time.monotonic()

    def slow_call() -> str:
        time.sleep(10)
        return "late"

    with pytest.raises(TimeoutError, match="slow_call"):
        _with_retry(slow_call, retries=0, timeout_sec=1, label="slow_call")

    assert time.monotonic() - started < 2.5
