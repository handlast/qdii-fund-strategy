"""L3 全量跑批看门狗 v2:监控推进 + 并发自适应。

规则:
- 每 5 分钟检查一次;30 分钟无产出(或记录 PID 死亡)判定异常。
- 异常 → kill + 用降级并发重启(--all 幂等,断点续跑)。
- 最近 5 个日期文件 error 率 > 5% → 同样降并发重启。
- 连续 2 小时正常且未到上限 → 提高并发并重启(应用新并发)。
- 并发范围 16..28,步长 2;API key 从环境变量或 .env 读取。

用法:
  python tools/watchdog_industry_l3.py            # 常驻
  python tools/watchdog_industry_l3.py --once      # 跑一轮检查即退出(自检)
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
L3_DIR = ROOT / "data" / "reports" / "industry_l3"
LOG = ROOT / "logs" / "l3_watchdog.log"
STATE = ROOT / "logs" / "l3_watchdog_state.json"
LOCK = ROOT / "logs" / "l3_watchdog.lock"

CHECK_INTERVAL = 300       # 5 分钟检查一次
NO_OUTPUT_TIMEOUT = 1800   # 30 分钟无产出视为卡死
LOCK_MAX_AGE = 600         # lock 心跳 10 分钟内视为有活看门狗
ERR_RATE_LIMIT = 0.05      # 最近 5 文件 error 率阈值
RECENT_FILES = 5

DEFAULT_WORKERS = 24       # 用户要求先试 24
MIN_WORKERS = 16
MAX_WORKERS = 28
STEP = 2
UP_AFTER_CYCLES = 24       # 连续正常 2 小时后升并发


def log(msg):
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


REPORTED_DIR = ROOT / "logs" / "l3_quality"
QUALITY_WINDOW = 7200   # 检查最近 2 小时完成的文件
QUALITY_INTERVAL = 6    # 每 6 个循环(30 分钟)检查一次
QUALITY_ERR_RATE = 0.03
QUALITY_BULL_MIN = 0.30
QUALITY_BULL_MAX = 0.95
QUALITY_LOGIC_RATE = 0.30


def quality_check(state):
    """检查最近 2 小时产出文件质量;异常写报告并自动上报 Codex 修复。"""
    now = time.time()
    files = [f for f in L3_DIR.glob("*.jsonl") if now - f.stat().st_mtime <= QUALITY_WINDOW]
    if not files:
        return None
    issues = []
    for f in sorted(files):
        rows = []
        for line in f.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except Exception as e:
                issues.append({"file": f.name, "type": "bad_json_line", "detail": str(e)[:200]})
        if not rows:
            continue
        errs = [r for r in rows if (r.get("result") or {}).get("error")]
        rate = len(errs) / len(rows)
        if rate > QUALITY_ERR_RATE:
            issues.append({"file": f.name, "type": "error_rate", "rate": round(rate, 3),
                           "n": len(errs), "total": len(rows)})
        valid = [r for r in rows if not (r.get("result") or {}).get("error")]
        if len(valid) >= 10:
            dirs = [(r.get("result") or {}).get("direction") for r in valid]
            bull = sum(1 for d in dirs if d == "看多")
            ratio = bull / len(dirs)
            if ratio > QUALITY_BULL_MAX or ratio < QUALITY_BULL_MIN:
                issues.append({"file": f.name, "type": "direction_ratio",
                               "bull_ratio": round(ratio, 3), "n": len(dirs)})
            no_logic = sum(1 for r in valid if not (r.get("result") or {}).get("logic"))
            if no_logic / len(valid) > QUALITY_LOGIC_RATE:
                issues.append({"file": f.name, "type": "logic_missing",
                               "rate": round(no_logic / len(valid), 3)})
    if not issues:
        return None
    REPORTED_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    report = {"time": datetime.now().isoformat(),
              "issues": issues,
              "files": [f.name for f in sorted(files)]}
    rp = REPORTED_DIR / f"{ts}.json"
    rp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"质量异常 {len(issues)} 项,报告 {rp.name}")
    if state.get("last_quality_files") == report["files"]:
        log("该批次已记录过,跳过")
        return report
    state["last_quality_files"] = report["files"]
    write_state(state)
    pending = REPORTED_DIR / "PENDING.md"
    with open(pending, "a", encoding="utf-8") as f:
        f.write(f"- {ts} {rp.name}: " + "; ".join(
            f"{i['file']} {i['type']}({i.get('rate', i.get('n', ''))})"
            for i in issues[:5]) + "\n")
    log(f"已加入待修队列 {pending.name}(由 Codex 本窗口处理)")
    return report


def latest_output_age():
    files = list(L3_DIR.glob("*.jsonl"))
    if not files:
        return None
    return time.time() - max(f.stat().st_mtime for f in files)


def recent_error_rate():
    now = time.time()
    files = [f for f in L3_DIR.glob("*.jsonl") if now - f.stat().st_mtime <= QUALITY_WINDOW]
    total = errs = 0
    for f in files:
        try:
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                total += 1
                if (row.get("result") or {}).get("error"):
                    errs += 1
        except Exception:
            continue
    return (errs / total) if total else 0.0


def read_state():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def write_state(state):
    STATE.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")


def probe_api():
    """轻量探测 SiliconFlow API,返回是否可用。"""
    key = (os.environ.get("SILICONFLOW_API_KEY")
           or os.environ.get("LLM_API_KEY")
           or load_dotenv_key())
    if not key:
        return False
    body = json.dumps({"model": "THUDM/GLM-Z1-9B-0414",
                       "messages": [{"role": "user", "content": "hi"}],
                       "max_tokens": 1}).encode("utf-8")
    try:
        req = urllib.request.Request("https://api.siliconflow.cn/v1/chat/completions",
                                     data=body, headers={
                                         "Content-Type": "application/json",
                                         "Authorization": "Bearer " + key})
        with urllib.request.urlopen(req, timeout=15) as r:
            r.read()
        return True
    except Exception:
        return False


def pid_alive(pid):
    if not pid:
        return False
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"Get-Process -Id {pid} -ErrorAction SilentlyContinue"],
            capture_output=True, text=True, timeout=20)
        return str(pid) in r.stdout
    except Exception:
        return True  # 无法确认时假定存活,避免误杀


def kill_pid(pid):
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                       capture_output=True, timeout=30)
    except Exception as e:
        log(f"kill {pid} 异常: {e!r}")


def load_dotenv_key():
    env_file = ROOT / ".env"
    if not env_file.exists():
        return None
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() in ("SILICONFLOW_API_KEY", "LLM_API_KEY"):
            v = v.strip().strip('"').strip("'")
            if v:
                return v
    return None


def start_runner(workers):
    key = (os.environ.get("SILICONFLOW_API_KEY")
           or os.environ.get("LLM_API_KEY")
           or load_dotenv_key())
    if not key:
        log("!! 缺少 API key(环境变量/.env),不重启(避免静默失败)")
        return None
    env = os.environ.copy()
    env["SILICONFLOW_API_KEY"] = key
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
              "http_proxy", "https_proxy", "all_proxy"):
        env.pop(k, None)
    cmd = [sys.executable, "scripts/industry_report_l3.py", "--all",
           "--workers", str(workers)]
    out = open(ROOT / "logs" / "l3_full.log", "a", encoding="utf-8")
    err = open(ROOT / "logs" / "l3_full.err.log", "a", encoding="utf-8")
    p = subprocess.Popen(
        cmd, cwd=ROOT, env=env, stdout=out, stderr=err,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
    )
    log(f"已重启跑批 PID={p.pid} workers={workers}")
    return p.pid


def restart(state, workers, reason):
    last_event = state.get("last_event")
    if last_event:
        try:
            since = time.time() - datetime.fromisoformat(last_event).timestamp()
        except Exception:
            since = 9999
        if since < 20 * 60:
            log(f"距上次重启 {since/60:.0f} 分钟(<20),跳过({reason})")
            return
    pid = state.get("pid")
    if pid and pid_alive(pid):
        log(f"kill {pid}({reason})")
        kill_pid(pid)
        time.sleep(3)
    new_pid = start_runner(workers)
    if new_pid:
        state.update({"pid": new_pid, "workers": workers, "ok_cycles": 0,
                      "last_event": datetime.now().isoformat()})
        write_state(state)


def all_done():
    """全量(2023-01-01..今天)待跑为 0 时返回 True,复用 runner --all --dry-run。"""
    key = (os.environ.get("SILICONFLOW_API_KEY")
           or os.environ.get("LLM_API_KEY")
           or load_dotenv_key())
    env = os.environ.copy()
    if key:
        env["SILICONFLOW_API_KEY"] = key
    try:
        r = subprocess.run(
            [sys.executable, "scripts/industry_report_l3.py", "--all", "--dry-run"],
            capture_output=True, text=True, timeout=600, cwd=ROOT, env=env)
    except Exception as e:
        log(f"完成性检查异常: {e!r}")
        return False
    m = re.search(r"待跑 (\d+) 条", r.stdout)
    return bool(m) and int(m.group(1)) == 0


def check_once():
    state = read_state()
    pid = state.get("pid")
    workers = state.get("workers") or DEFAULT_WORKERS
    ok_cycles = state.get("ok_cycles") or 0
    alive = pid_alive(pid) if pid else False
    age = latest_output_age()

    if age is None:
        log("尚无产出文件")
        if not alive:
            restart(state, workers, "无产出且进程不在")
        return

    if alive and state.get("last_event"):
        try:
            since_restart = time.time() - datetime.fromisoformat(state["last_event"]).timestamp()
        except Exception:
            since_restart = 0
        if since_restart < NO_OUTPUT_TIMEOUT:
            log(f"PID {pid} 存活(启动 {since_restart/60:.0f} 分钟,宽限期内),产出 {age/60:.1f} 分钟前,等待")
            return

    if alive and age <= NO_OUTPUT_TIMEOUT:
        # 正常推进
        err_rate = recent_error_rate()
        if err_rate > ERR_RATE_LIMIT:
            log(f"error 率 {err_rate:.1%} 超阈值,降并发 {workers}->{max(MIN_WORKERS, workers - STEP)}")
            restart(state, max(MIN_WORKERS, workers - STEP), "error 率过高")
            return
        ok_cycles += 1
        if ok_cycles >= UP_AFTER_CYCLES and workers < MAX_WORKERS and age < 600:
            new_w = min(MAX_WORKERS, workers + STEP)
            log(f"连续正常 {ok_cycles} 轮,升并发 {workers}->{new_w}")
            restart(state, new_w, "升并发")
            return
        state["ok_cycles"] = ok_cycles
        write_state(state)
        log(f"PID={pid} 存活,产出 {age/60:.1f} 分钟前,workers={workers},正常推进")
        return

    if alive:
        if not probe_api():
            log(f"PID {pid} 无产出且 API 探测失败,暂停重启(等待 API 恢复)")
            state["api_down_since"] = datetime.now().isoformat()
            write_state(state)
            return
        log(f"PID {pid} 存活但 {age/60:.0f} 分钟无产出,API 正常,判定卡死,降并发")
        restart(state, max(MIN_WORKERS, workers - STEP), "卡死")
    else:
        if all_done():
            log("全量 L3 已完成(待跑 0 条),看门狗退出")
            sys.exit(0)
        log(f"PID {pid} 不在,最后产出 {age/60:.0f} 分钟前,保持并发重启")
        restart(state, workers, "进程退出")


def main():
    once = "--once" in sys.argv
    if not once:
        if LOCK.exists() and time.time() - LOCK.stat().st_mtime < LOCK_MAX_AGE:
            print("已有看门狗在运行(lock 新鲜),退出")
            return
    log("看门狗 v3 启动" + ("(自检)" if once else ""))
    cycle = 0
    while True:
        try:
            check_once()
        except Exception as e:
            log(f"检查异常: {e!r}")
        if once:
            return
        cycle += 1
        if cycle % QUALITY_INTERVAL == 0:
            try:
                quality_check(read_state())
            except Exception as e:
                log(f"质检异常: {e!r}")
        LOCK.write_text(str(os.getpid()))
        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()
