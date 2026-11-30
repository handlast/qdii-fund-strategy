"""任务运行器 — subprocess 跑脚本，逐行 stdout 推送进度。

线程安全：subprocess 在独立线程运行，用 queue.Queue 与 asyncio 桥接。
"""

from __future__ import annotations

import queue
import re
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
PYTHON = sys.executable


class TaskBlockedError(RuntimeError):
    """Raised before task state/thread creation when the formal Gate blocks."""

    def __init__(self, decision: dict[str, Any]) -> None:
        self.decision = decision
        super().__init__(str(decision.get("reason") or "formal_gate_blocked"))


def _evaluate_task_gate(task_name: str) -> dict[str, Any]:
    from scripts.check_backtest_eligibility import evaluate_formal_gate

    return evaluate_formal_gate(task_name)

# ── 脚本注册表 ────────────────────────────────────────────────────────────────

TASK_REGISTRY: dict[str, dict[str, Any]] = {
    "daily_signal": {
        "script": "strategies/daily_strategy.py",
        "desc": "每日信号生成",
        "args": [],
        "progress_re": [re.compile(r"(\d{4}-\d{2}-\d{2})")],
    },
    "industry_daily": {
        "script": "scripts/industry_report_daily.py",
        "desc": "行业研报每日增量采集 + L2 热力重算（args=--l3 追加 9B 分类）",
        "args": [],
        "progress_re": [
            re.compile(r"增量拉取: ok=(\d+) skip=(\d+)"),
            re.compile(r"输出 (\d+) 天 / (\d+) 行"),
        ],
    },
    "daily_fetch": {
        "script": "scripts/daily_fetch.py",
        "desc": "每日抓取流水线",
        "args": [],
        "progress_re": [
            re.compile(r"step\s+(\d+)/(\d+)", re.I),
        ],
    },
    "daily_pipeline": {
        "script": "scripts/daily_pipeline.py",
        "desc": "每日抓取 + 每日信号",
        "args": [],
        "progress_re": [
            re.compile(r"step\s+(\d+)/(\d+)", re.I),
        ],
    },
    "ic_full": {
        "script": "scripts/ic_suite.py",
        "args": ["full"],
        "desc": "全因子 IC 测试",
        "progress_re": [
            re.compile(r"IC.*?(\d+)/(\d+)"),
            re.compile(r"因子.*?(\d+)/(\d+)"),
        ],
    },
    "ic_rolling": {
        "script": "scripts/ic_suite.py",
        "args": ["rolling"],
        "desc": "滚动 IC 审计",
        "progress_re": [re.compile(r"(\d+)/(\d+)")],
    },
    "factor_mine": {
        "script": "scripts/ga_factor_combine.py",
        "args": ["--stream"],
        "desc": "GA 因子挖掘",
        "progress_re": [
            re.compile(r"IC.*?(\d+)/(\d+)"),
            re.compile(r"窗口\s+(\d+)/(\d+)"),
        ],
    },
    "gp_evolve": {
        "script": "scripts/gp_factor_evolve.py",
        "args": ["--stream"],
        "desc": "GP 因子进化",
        "progress_re": [
            re.compile(r"funds:\s*(\d+)/(\d+)"),
            re.compile(r"Window\s+(\d+)/(\d+)"),
        ],
        "stream_progress": [
            re.compile(r"funds:\s*(\d+)/(\d+)"),
        ],
    },
    "walkforward": {
        "script": "scripts/factor_walkforward.py",
        "args": ["--stream"],
        "desc": "Walk-Forward 回测",
        "progress_re": [
            re.compile(r"period\s+(\d+)/(\d+)", re.I),
            re.compile(r"周期.*?(\d+)/(\d+)"),
            re.compile(r"wf_period.*?\"period\":\s*(\d+)"),
        ],
    },
    "register": {
        "script": "scripts/_register_factors.py",
        "args": [],
        "desc": "因子注册",
        "progress_re": [],
    },
    "alphalens": {
        "script": "scripts/ic_alphalens_all.py",
        "args": [],
        "desc": "全因子IC测试",
        "progress_re": [
            re.compile(r"IC.*?(\d+)/(\d+)"),
            re.compile(r"tsfresh.*?(\d+)"),
            re.compile(r"(\w+):.*?(\d+)\s*因子"),
        ],
    },
    "ic_test": {
        "script": "scripts/ic_test.py",
        "args": [],
        "desc": "IC显著性检验",
        "progress_re": [
            re.compile(r"IC.*?(\d+)/(\d+)"),
            re.compile(r"检验.*?(\d+)"),
        ],
    },
    "factor_eval": {
        "script": "scripts/factor_eval.py",
        "args": [],
        "desc": "因子评价（alphalens风格）",
        "progress_re": [
            re.compile(r"EVAL.*?(\d+)/(\d+)"),
        ],
    },
}


# ── 任务状态 ──────────────────────────────────────────────────────────────────


@dataclass
class TaskState:
    task_id: str
    task_name: str
    status: str = "pending"
    progress: float = 0.0
    step: str = ""
    log_lines: list[str] = field(default_factory=list)
    start_time: float = 0.0
    end_time: float = 0.0
    result: dict | None = None
    error: str = ""
    # 线程安全的消息队列，WebSocket 轮询读取
    msg_queue: queue.Queue = field(default_factory=queue.Queue)


_tasks: dict[str, TaskState] = {}


def get_all_tasks() -> list[dict]:
    return [_task_dict(t) for t in _tasks.values()]


def get_task(task_id: str) -> dict | None:
    t = _tasks.get(task_id)
    return _task_dict(t) if t else None


def _task_dict(t: TaskState) -> dict:
    return {
        "task_id": t.task_id,
        "task_name": t.task_name,
        "desc": TASK_REGISTRY.get(t.task_name, {}).get("desc", ""),
        "status": t.status,
        "progress": round(t.progress, 1),
        "step": t.step,
        "log_lines": t.log_lines[-200:],
        "start_time": t.start_time,
        "end_time": t.end_time,
        "result": t.result,
        "error": t.error,
    }


def poll_messages(task_id: str, timeout: float = 0.1) -> list[dict]:
    """非阻塞读取任务消息队列中的所有消息。"""
    t = _tasks.get(task_id)
    if not t:
        return []
    msgs = []
    while True:
        try:
            msgs.append(t.msg_queue.get_nowait())
        except queue.Empty:
            break
    return msgs


# ── 进度解析 ──────────────────────────────────────────────────────────────────


def _parse_progress(task_name: str, line: str) -> float | None:
    patterns = TASK_REGISTRY.get(task_name, {}).get("progress_re", [])
    for i, pat in enumerate(patterns):
        m = pat.search(line)
        if m:
            groups = m.groups()
            if len(groups) >= 2:
                try:
                    cur, total = float(groups[0]), float(groups[1])
                    if total > 0:
                        pct = cur / total
                        # 多阶段：第一个regex→0-25%，后续→25-100%
                        if len(patterns) > 1:
                            if i == 0:
                                return min(pct * 25, 25)
                            return min(25 + pct * 75, 100)
                        return min(pct * 100, 100)
                except ValueError:
                    pass
    return None


# ── 任务执行 ──────────────────────────────────────────────────────────────────


async def start_task(task_name: str, extra_args: list[str] | None = None) -> str:
    reg = TASK_REGISTRY.get(task_name)
    if not reg:
        raise ValueError(f"unknown task: {task_name}")

    # Gate before UUID/task state/thread creation so blocked requests have no
    # observable task or subprocess side effect.
    decision = _evaluate_task_gate(task_name)
    if not decision.get("allowed", False):
        raise TaskBlockedError(decision)

    task_id = uuid.uuid4().hex[:8]
    script = _ROOT / reg["script"]
    args = [PYTHON, str(script)] + reg["args"] + (extra_args or [])

    state = TaskState(task_id=task_id, task_name=task_name)
    state.status = "running"
    state.start_time = time.time()
    state.args = args
    _tasks[task_id] = state

    t = threading.Thread(target=_run, args=(task_id,), daemon=True)
    t.start()
    return task_id


def _run(task_id: str):
    """在线程中同步执行子进程。"""
    state = _tasks[task_id]
    args = state.args

    state.msg_queue.put({"type": "start", "task_id": task_id})

    try:
        import os
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
        proc = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=str(_ROOT),
            env=env,
        )

        assert proc.stdout is not None
        for raw_line in iter(proc.stdout.readline, b""):
            line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
            state.log_lines.append(line)

            pct = _parse_progress(state.task_name, line)
            if pct is not None and pct > state.progress:
                state.progress = pct
                state.step = line[:80]

            # 检测 JSON 数据行（脚本流式输出）
            data_msg = None
            if line.startswith("{"):
                try:
                    import json as _json
                    parsed = _json.loads(line)
                    if isinstance(parsed, dict) and "type" in parsed:
                        data_msg = {**parsed, "task_id": task_id}
                except (ValueError, TypeError):
                    pass

            if data_msg:
                if data_msg.get("type") == "wf_period" and "period" in data_msg:
                    period = float(data_msg["period"])
                    total = float(data_msg.get("total_periods") or data_msg.get("total") or 0)
                    state.progress = min(period / total * 100, 100) if total > 0 else period
                    state.step = f"P{int(period)}/{int(total)}" if total > 0 else f"P{int(period)}"
                elif data_msg.get("type") == "ga_window" and "window" in data_msg:
                    w, total = data_msg["window"], data_msg.get("total_windows", 1)
                    state.progress = w / total * 100
                    state.step = f"W{w}/{total}"
                state.msg_queue.put(data_msg)
            else:
                state.msg_queue.put({
                    "type": "log",
                    "task_id": task_id,
                    "line": line,
                    "progress": round(state.progress, 1),
                    "step": state.step,
                })

        proc.wait()

        if proc.returncode == 0:
            state.status = "done"
            state.progress = 100
            state.end_time = time.time()
            state.result = {"exit_code": 0, "elapsed": round(state.end_time - state.start_time, 1)}
            state.msg_queue.put({"type": "done", "task_id": task_id, "result": state.result})
        else:
            state.status = "error"
            state.end_time = time.time()
            state.error = f"exit code {proc.returncode}"
            state.result = {"exit_code": proc.returncode, "elapsed": round(state.end_time - state.start_time, 1)}
            state.msg_queue.put({"type": "error", "task_id": task_id, "msg": state.error})

    except Exception as e:
        import traceback
        state.status = "error"
        state.end_time = time.time()
        state.error = str(e)
        tb = traceback.format_exc()
        state.log_lines.append(f"[runner] {e}\n{tb}")
        state.msg_queue.put({"type": "error", "task_id": task_id, "msg": str(e)})
