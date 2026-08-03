"""Capture a live Codex / Windows Terminal window, show clickable options, inject choice."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

# Reuse popup helpers
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from popup import Option, format_result, normalize_options, show_popup  # noqa: E402


ACTION_REQUIRED_RE = re.compile(r"Action\s*Required", re.I)
CODEX_HINT_RE = re.compile(r"codex|openai-codex|Action\s*Required", re.I)
NUMBERED_OPTION_RE = re.compile(
    r"(?m)^\s*(?:\[)?([1-9])(?:\])?[\).:、\-\s]\s*(.+?)\s*$"
)


@dataclass
class CapturedWindow:
    hwnd: int
    pid: int
    title: str
    class_name: str
    rect: Tuple[int, int, int, int]
    score: int = 0

    @property
    def onscreen(self) -> bool:
        l, t, r, b = self.rect
        return (r - l) > 120 and (b - t) > 80 and l > -10000 and t > -10000

    @property
    def action_required(self) -> bool:
        return bool(ACTION_REQUIRED_RE.search(self.title or ""))


def _require_win32():
    try:
        import win32con  # noqa: F401
        import win32gui  # noqa: F401
        import win32process  # noqa: F401
        import win32ui  # noqa: F401
        from ctypes import windll  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "pywin32 is required for window capture. Install: pip install pywin32"
        ) from exc


def list_candidate_windows() -> List[CapturedWindow]:
    _require_win32()
    import win32gui
    import win32process

    found: List[CapturedWindow] = []

    def cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return True
        title = win32gui.GetWindowText(hwnd) or ""
        cls = win32gui.GetClassName(hwnd) or ""
        if not title and cls != "CASCADIA_HOSTING_WINDOW_CLASS":
            return True
        interest = (
            cls == "CASCADIA_HOSTING_WINDOW_CLASS"
            or "Terminal" in cls
            or ACTION_REQUIRED_RE.search(title)
            or "Codex" in title
            or "codex" in title.lower()
        )
        if not interest:
            return True
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
        except Exception:
            pid = 0
        try:
            rect = win32gui.GetWindowRect(hwnd)
        except Exception:
            rect = (0, 0, 0, 0)
        found.append(
            CapturedWindow(
                hwnd=int(hwnd),
                pid=int(pid),
                title=title,
                class_name=cls,
                rect=tuple(rect),  # type: ignore[arg-type]
            )
        )
        return True

    win32gui.EnumWindows(cb, None)
    return found


def score_window(win: CapturedWindow, prefer_hwnd: int = 0, prefer_substr: str = "") -> int:
    score = 0
    title = win.title or ""
    if prefer_hwnd and win.hwnd == prefer_hwnd:
        score += 1000
    if prefer_substr and prefer_substr.lower() in title.lower():
        score += 220
        if win.onscreen:
            score += 80
    # On-screen Action Required is strongest; off-screen AR is weaker than a visible running session.
    if win.action_required:
        score += 320 if win.onscreen else 90
    if win.onscreen:
        score += 100
    if win.class_name == "CASCADIA_HOSTING_WINDOW_CLASS":
        score += 20
    # spinner / running markers often used by Codex TUI titles
    if re.search(r"[⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏]", title):
        score += 40
    if CODEX_HINT_RE.search(title):
        score += 40
    # foreground boost applied by caller
    return score


def get_foreground_hwnd() -> int:
    _require_win32()
    import win32gui

    return int(win32gui.GetForegroundWindow() or 0)


def pick_codex_window(
    prefer_hwnd: int = 0,
    prefer_substr: str = "",
    require_action: bool = False,
) -> Optional[CapturedWindow]:
    wins = list_candidate_windows()
    if not wins:
        return None
    fg = get_foreground_hwnd()
    ranked: List[CapturedWindow] = []
    for w in wins:
        s = score_window(w, prefer_hwnd=prefer_hwnd, prefer_substr=prefer_substr)
        if w.hwnd == fg:
            s += 80
        if require_action and not w.action_required:
            continue
        w.score = s
        ranked.append(w)
    if not ranked and require_action:
        return None
    if not ranked:
        ranked = wins
        for w in ranked:
            w.score = score_window(w, prefer_hwnd=prefer_hwnd, prefer_substr=prefer_substr)
    ranked.sort(key=lambda x: (x.score, x.onscreen, x.hwnd), reverse=True)
    return ranked[0]


def restore_and_focus(hwnd: int) -> None:
    _require_win32()
    import win32con
    import win32gui

    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    # If off-screen (minimized to tray coords), restore
    try:
        l, t, r, b = win32gui.GetWindowRect(hwnd)
        if l < -10000 or t < -10000:
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    except Exception:
        pass
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        # fallback: attach thread input
        try:
            import win32process
            import win32api

            fg = win32gui.GetForegroundWindow()
            cur_tid = win32api.GetCurrentThreadId()
            fg_tid, _ = win32process.GetWindowThreadProcessId(fg)
            tgt_tid, _ = win32process.GetWindowThreadProcessId(hwnd)
            win32process.AttachThreadInput(cur_tid, fg_tid, True)
            win32process.AttachThreadInput(cur_tid, tgt_tid, True)
            win32gui.BringWindowToTop(hwnd)
            win32gui.SetForegroundWindow(hwnd)
            win32process.AttachThreadInput(cur_tid, fg_tid, False)
            win32process.AttachThreadInput(cur_tid, tgt_tid, False)
        except Exception:
            pass
    time.sleep(0.15)


def capture_window_image(hwnd: int, out_path: Path) -> Path:
    _require_win32()
    import win32gui
    import win32ui
    from ctypes import windll
    from PIL import Image

    restore_and_focus(hwnd)
    left, top, right, bot = win32gui.GetWindowRect(hwnd)
    width = max(right - left, 1)
    height = max(bot - top, 1)

    hwnd_dc = win32gui.GetWindowDC(hwnd)
    mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
    save_dc = mfc_dc.CreateCompatibleDC()
    bitmap = win32ui.CreateBitmap()
    bitmap.CreateCompatibleBitmap(mfc_dc, width, height)
    save_dc.SelectObject(bitmap)
    # PW_RENDERFULLCONTENT = 2
    result = windll.user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), 2)
    if result != 1:
        # fallback BitBlt from screen
        save_dc.BitBlt((0, 0), (width, height), mfc_dc, (0, 0), 0x00CC0020)

    info = bitmap.GetInfo()
    bits = bitmap.GetBitmapBits(True)
    img = Image.frombuffer(
        "RGB",
        (info["bmWidth"], info["bmHeight"]),
        bits,
        "raw",
        "BGRX",
        0,
        1,
    )
    win32gui.DeleteObject(bitmap.GetHandle())
    save_dc.DeleteDC()
    mfc_dc.DeleteDC()
    win32gui.ReleaseDC(hwnd, hwnd_dc)

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)
    return out_path


    cmd = shutil.which("tesseract")
    if not cmd:
        return ""
    pytesseract.pytesseract.tesseract_cmd = cmd
    try:
        return pytesseract.image_to_string(Image.open(image_path), lang="eng+chi_sim")
    except Exception:
        try:
            return pytesseract.image_to_string(Image.open(image_path), lang="eng")
        except Exception:
            return ""


def parse_numbered_options(text: str) -> List[Option]:
    opts: List[Option] = []
    seen = set()
    for m in NUMBERED_OPTION_RE.finditer(text or ""):
        oid, label = m.group(1), m.group(2).strip()
        if oid in seen:
            continue
        # filter noise
        if len(label) > 120:
            label = label[:117] + "..."
        if len(label) < 1:
            continue
        seen.add(oid)
        opts.append(Option(id=oid, label=label))
    return opts





def _looks_like_choice_menu(text: str, opts: Sequence[Option]) -> bool:
    """Only accept real user-choice menus, never doc/status numbered lists."""
    if len(opts) < 2 or len(opts) > 8:
        return False
    labels = [o.label.strip() for o in opts]
    avg_len = sum(len(x) for x in labels) / len(labels)
    max_len = max(len(x) for x in labels)
    if avg_len > 40 or max_len > 64:
        return False
    # docs / implementation notes
    if sum(1 for x in labels if x.startswith("**")) >= 2:
        return False
    if sum(1 for x in labels if re.search(r"[A-Za-z]:\\|/home/|\.md\b|\.py\b|`--|选项来源|OCR|会话日志", x)) >= 1:
        return False
    if re.search(r"###\s|##\s|当前行为|按钮文案|快速使用|修复内容|Status:", text or ""):
        return False

    first_opt = re.search(r"(?m)^\s*(?:\[)?1(?:\])?[\).:、\-\s]", text or "")
    pre = (text or "")[: first_opt.start()][-160:] if first_opt else ""
    # IMPORTANT: only look at prose before options, never inside labels
    if not re.search(
        r"(请选择|请确认|请选|选择一个|选一个|确认一下|是否继续|如何处理|你希望|要我|choose one|select one|pick one)",
        pre,
        re.I,
    ):
        action_labels = sum(
            1
            for x in labels
            if re.search(
                r"^(继续|取消|同意|拒绝|允许|修改|重试|跳过|Yes|No|Always|Cancel|Approve|Reject)\b",
                x,
                re.I,
            )
        )
        return action_labels >= 2 and avg_len <= 20
    return True

def extract_consecutive_options(text: str, require_choice_menu: bool = True) -> List[Option]:
    """Extract a clean 1..N option run from free text (native Codex option blocks)."""
    raw = parse_numbered_options(text or "")
    if not raw:
        return []
    by_id = {}
    for opt in raw:
        if opt.id not in by_id:
            by_id[opt.id] = opt
    run: List[Option] = []
    for i in range(1, 10):
        key = str(i)
        if key not in by_id:
            break
        label = by_id[key].label.strip()
        label = re.sub(r"\s+", " ", label)
        if len(label) > 100:
            label = label[:97] + "..."
        run.append(Option(id=key, label=label, description=by_id[key].description))
    if len(run) >= 2:
        if (not require_choice_menu) or _looks_like_choice_menu(text, run):
            return run
        return []
    if len(by_id) >= 2:
        ordered = [by_id[k] for k in sorted(by_id.keys(), key=lambda x: (len(x), x))][:8]
        if (not require_choice_menu) or _looks_like_choice_menu(text, ordered):
            return ordered
    return []


def _assistant_texts_from_rollout(path: Path, limit_lines: int = 4000) -> List[str]:
    import json

    texts: List[str] = []
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            # read tail efficiently for large files
            fh.seek(0, 2)
            size = fh.tell()
            chunk = min(size, 2_500_000)
            fh.seek(size - chunk)
            data = fh.read()
    except Exception:
        return []
    lines = data.splitlines()[-limit_lines:]
    meta_cwd = ""
    meta_id = ""
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            j = json.loads(line)
        except Exception:
            continue
        payload = j.get("payload") or {}
        top = j.get("type")
        ptype = payload.get("type") if isinstance(payload, dict) else None
        if top == "session_meta" and isinstance(payload, dict):
            meta_cwd = str(payload.get("cwd") or "")
            meta_id = str(payload.get("id") or payload.get("session_id") or "")
        if top == "event_msg" and ptype == "agent_message":
            t = payload.get("text") or payload.get("message") or ""
            if t:
                texts.append(str(t))
        if top == "response_item" and ptype == "message" and payload.get("role") == "assistant":
            content = payload.get("content")
            parts: List[str] = []
            if isinstance(content, list):
                for c in content:
                    if isinstance(c, dict) and c.get("text"):
                        parts.append(str(c.get("text")))
                    elif isinstance(c, str):
                        parts.append(c)
            elif isinstance(content, str):
                parts.append(content)
            if parts:
                texts.append("\n".join(parts))
    # stash meta on function attribute for ranking
    _assistant_texts_from_rollout.last_meta = {"cwd": meta_cwd, "id": meta_id, "path": str(path)}  # type: ignore[attr-defined]
    return texts


def find_native_options_from_sessions(
    prefer_substr: str = "",
    sessions_root: Optional[Path] = None,
    max_files: int = 12,
) -> Tuple[List[Option], str]:
    """Parse recent Codex rollout logs for native numbered option lists."""
    root = Path(sessions_root or (Path.home() / ".codex" / "sessions"))
    if not root.is_dir():
        return [], "session: missing ~/.codex/sessions"

    files = sorted(root.rglob("rollout-*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[
        : max_files
    ]
    prefer = (prefer_substr or "").strip().lower()
    best: Tuple[List[Option], str, float] = ([], "", -1.0)

    for f in files:
        try:
            mtime = f.stat().st_mtime
        except Exception:
            continue
        texts = _assistant_texts_from_rollout(f)
        meta = getattr(_assistant_texts_from_rollout, "last_meta", {}) or {}
        cwd = str(meta.get("cwd") or "").lower()
        score = mtime
        if prefer and prefer in cwd:
            score += 1_000_000
        if prefer and prefer in f.name.lower():
            score += 100_000
        # scan newest messages first
        for text in reversed(texts[-20:]):
            opts = extract_consecutive_options(text, require_choice_menu=True)
            if len(opts) >= 2:
                ids = [o.id for o in opts]
                if "1" in ids and "2" in ids:
                    # boost shorter menus and recent messages
                    avg = sum(len(o.label) for o in opts) / len(opts)
                    local = score + max(0, 80 - avg)
                    if re.search(r"请选择|请确认|Action Required|choose|select one|是否", text or "", re.I):
                        local += 200
                    snippet = re.sub(r"\s+", " ", text.strip())[:160]
                    source = f"session:{f.name} | cwd={meta.get('cwd','')} | {snippet}"
                    if local > best[2]:
                        best = (opts, source, local)
                    # keep scanning for a better/higher-score choice menu in same file
    if best[0]:
        return best[0], best[1]
    return [], "session: no numbered options found in recent agent messages"


def ocr_image_text(image_path: Path) -> str:
    """OCR screenshot text. Tries Windows OCR (winocr) then tesseract."""
    path = Path(image_path)
    if not path.is_file():
        return ""

    # 1) winocr (Windows.Media.Ocr)
    try:
        from PIL import Image
        import winocr

        img = Image.open(path)
        # prefer Chinese if available, fall back to engine default
        for lang in (None, "zh-Hans-CN", "zh-CN", "en-US", "en"):
            try:
                if lang is None:
                    result = winocr.recognize_pil_sync(img)
                else:
                    result = winocr.recognize_pil_sync(img, lang)
                text = getattr(result, "text", None) or getattr(result, "Text", None)
                if text is None and isinstance(result, dict):
                    text = result.get("text") or "\n".join(
                        (ln.get("text") if isinstance(ln, dict) else str(getattr(ln, "text", "") or ""))
                        for ln in (result.get("lines") or [])
                    )
                if isinstance(text, str) and text.strip().startswith("{"):
                    text = ""
                if text and "Add-WindowsCapability" not in text and len(text.strip()) > 0:
                    return str(text)
            except AssertionError:
                continue
            except TypeError:
                # signature without lang
                try:
                    result = winocr.recognize_pil_sync(img)
                    text = getattr(result, "text", None) or str(result)
                    if text and "Add-WindowsCapability" not in text:
                        return str(text)
                except Exception:
                    pass
                break
            except Exception:
                continue
    except Exception:
        pass

    # 2) pytesseract if binary present
    try:
        import shutil
        import pytesseract
        from PIL import Image

        cmd = shutil.which("tesseract")
        for cand in (
            cmd,
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        ):
            if cand and Path(cand).exists():
                pytesseract.pytesseract.tesseract_cmd = cand
                try:
                    return pytesseract.image_to_string(Image.open(path), lang="eng+chi_sim")
                except Exception:
                    try:
                        return pytesseract.image_to_string(Image.open(path), lang="eng")
                    except Exception:
                        return ""
    except Exception:
        pass
    return ""


def default_options_for_window(win: CapturedWindow) -> List[Option]:
    """Fallback key panel when native menu text cannot be parsed."""
    if win.action_required:
        return normalize_options(
            [
                Option("y", "Yes / 允许一次", "发送 y", recommended=True),
                Option("a", "Always / 始终允许", "发送 a"),
                Option("n", "No / 拒绝", "发送 n"),
                Option("1", "发送 1", "若界面是 1/2/3 编号"),
                Option("2", "发送 2"),
                Option("3", "发送 3"),
                Option("enter", "发送 Enter", "确认当前高亮项"),
            ]
        )
    return normalize_options(
        [
            Option("1", "发送 1", "对照截图第 1 项", recommended=True),
            Option("2", "发送 2", "对照截图第 2 项"),
            Option("3", "发送 3", "对照截图第 3 项"),
            Option("4", "发送 4"),
            Option("5", "发送 5"),
            Option("6", "发送 6"),
            Option("y", "发送 y"),
            Option("n", "发送 n"),
            Option("enter", "发送 Enter", "确认当前高亮项"),
        ]
    )

def send_text_to_hwnd(hwnd: int, text: str, press_enter: bool = False) -> None:
    """Send keystrokes to target window using SendInput (more reliable for terminals)."""
    _require_win32()
    import ctypes
    from ctypes import wintypes
    import win32api
    import win32con
    import win32gui

    restore_and_focus(hwnd)
    time.sleep(0.12)

    INPUT_KEYBOARD = 1
    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_UNICODE = 0x0004

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class INPUT(ctypes.Structure):
        class _I(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT)]

        _anonymous_ = ("i",)
        _fields_ = [("type", wintypes.DWORD), ("i", _I)]

    def _send_vk(vk: int, up: bool = False) -> None:
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.ki = KEYBDINPUT(vk, 0, KEYEVENTF_KEYUP if up else 0, 0, None)
        ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def _send_unicode(ch: str) -> None:
        code = ord(ch)
        down = INPUT()
        down.type = INPUT_KEYBOARD
        down.ki = KEYBDINPUT(0, code, KEYEVENTF_UNICODE, 0, None)
        up = INPUT()
        up.type = INPUT_KEYBOARD
        up.ki = KEYBDINPUT(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, None)
        ctypes.windll.user32.SendInput(1, ctypes.byref(down), ctypes.sizeof(INPUT))
        ctypes.windll.user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(INPUT))

    for ch in text:
        if ch == "\n":
            _send_vk(win32con.VK_RETURN, False)
            _send_vk(win32con.VK_RETURN, True)
            continue
        # Digits / letters: use VkKeyScan + virtual key when possible, else unicode.
        vk = win32api.VkKeyScan(ch)
        if vk != -1 and (ord(ch) < 128):
            vk_code = vk & 0xFF
            shift = (vk >> 8) & 0x1
            if shift:
                _send_vk(win32con.VK_SHIFT, False)
            _send_vk(vk_code, False)
            _send_vk(vk_code, True)
            if shift:
                _send_vk(win32con.VK_SHIFT, True)
        else:
            _send_unicode(ch)
        time.sleep(0.03)

    if press_enter:
        time.sleep(0.05)
        _send_vk(win32con.VK_RETURN, False)
        _send_vk(win32con.VK_RETURN, True)

    # Keep focus on target
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        pass


def build_options(
    win: CapturedWindow,
    image_path: Optional[Path],
    explicit: Sequence[Option],
    prefer_substr: str = "",
) -> Tuple[List[Option], str]:
    note_parts = [f"窗口: {win.title}", f"hwnd={win.hwnd}"]
    if explicit:
        return list(normalize_options(list(explicit))), " | ".join(note_parts) + " | 选项来源: 命令行显式"

    # Approval UI: never use historical chat doc lists.
    if win.action_required:
        ocr_text = ocr_image_text(image_path) if image_path else ""
        parsed = []
        if ocr_text and not ocr_text.strip().startswith("{"):
            parsed = extract_consecutive_options(ocr_text, require_choice_menu=False)
            parsed = [o for o in parsed if len(o.label) <= 36]
        if len(parsed) >= 2:
            note_parts.append("选项来源: OCR(Action Required)")
            return normalize_options(parsed), " | ".join(note_parts)
        note_parts.append("选项来源: 审批键面板(y/a/n)")
        note_parts.append("请对照截图；Codex 审批常用 y=允许 a=始终 n=拒绝")
        return default_options_for_window(win), " | ".join(note_parts)

    session_opts, session_src = find_native_options_from_sessions(
        prefer_substr=prefer_substr or (win.title or "")
    )
    if session_opts:
        note_parts.append("选项来源: Codex会话原生编号选项")
        note_parts.append(session_src[:220])
        return normalize_options(session_opts), " | ".join(note_parts)

    ocr_text = ocr_image_text(image_path) if image_path else ""
    if ocr_text and not ocr_text.strip().startswith("{"):
        parsed = extract_consecutive_options(ocr_text, require_choice_menu=True)
        if parsed:
            note_parts.append("选项来源: OCR")
            return normalize_options(parsed), " | ".join(note_parts)

    note_parts.append("选项来源: 按键面板(未解析到原生菜单文案)")
    note_parts.append("请看截图里的原生选项，点对应数字/字母")
    return default_options_for_window(win), " | ".join(note_parts)

def show_capture_popup(
    title: str,
    prompt: str,
    options: Sequence[Option],
    image_path: Optional[Path] = None,
    timeout: float = 0.0,
) -> Optional[Option]:
    """Popup that can also display a captured window screenshot."""
    import tkinter as tk
    from tkinter import font as tkfont
    from PIL import Image, ImageTk

    selected: dict = {"option": None}
    root = tk.Tk()
    root.title(title)
    root.attributes("-topmost", True)
    root.resizable(True, True)
    bg, card, fg, muted, accent = "#0f172a", "#1e293b", "#e2e8f0", "#94a3b8", "#38bdf8"
    btn_bg, rec_bg, rec_fg, cancel_bg = "#334155", "#0ea5e9", "#0f172a", "#7f1d1d"
    root.configure(bg=bg)

    outer = tk.Frame(root, bg=bg, padx=14, pady=12)
    outer.pack(fill="both", expand=True)

    title_font = tkfont.Font(family="Microsoft YaHei UI", size=12, weight="bold")
    body_font = tkfont.Font(family="Microsoft YaHei UI", size=10)
    btn_font = tkfont.Font(family="Microsoft YaHei UI", size=11, weight="bold")
    desc_font = tkfont.Font(family="Microsoft YaHei UI", size=9)

    tk.Label(outer, text=title, font=title_font, bg=bg, fg=accent, anchor="w").pack(fill="x")
    tk.Label(
        outer,
        text=prompt,
        font=body_font,
        bg=card,
        fg=fg,
        anchor="w",
        justify="left",
        wraplength=720,
        padx=10,
        pady=8,
    ).pack(fill="x", pady=(8, 8))

    photo_ref = []
    if image_path and Path(image_path).is_file():
        try:
            im = Image.open(image_path)
            # fit width ~ 720
            max_w, max_h = 740, 320
            ratio = min(max_w / im.width, max_h / im.height, 1.0)
            if ratio < 1.0:
                im = im.resize((int(im.width * ratio), int(im.height * ratio)), Image.Resampling.LANCZOS)
            photo = ImageTk.PhotoImage(im)
            photo_ref.append(photo)
            frame = tk.Frame(outer, bg=card, padx=4, pady=4)
            frame.pack(fill="x", pady=(0, 8))
            tk.Label(frame, image=photo, bg=card).pack()
            tk.Label(
                frame,
                text="↑ 已捕捉的 Codex / Terminal 窗口画面",
                font=desc_font,
                bg=card,
                fg=muted,
            ).pack(anchor="w")
        except Exception as exc:
            tk.Label(
                outer,
                text=f"(截图显示失败: {exc})",
                font=desc_font,
                bg=bg,
                fg=muted,
            ).pack(anchor="w")

    def choose(opt: Option) -> None:
        selected["option"] = opt
        root.quit()

    def on_escape(_=None) -> None:
        selected["option"] = None
        root.quit()

    def on_enter(_=None) -> None:
        for opt in options:
            if opt.recommended:
                choose(opt)
                return
        if options:
            choose(options[0])

    def bind_number(event) -> None:
        ch = event.char
        if not ch:
            return
        for opt in options:
            if opt.id == ch:
                choose(opt)
                return
        if ch.isdigit():
            idx = int(ch) - 1
            if 0 <= idx < len(options):
                choose(options[idx])

    btn_frame = tk.Frame(outer, bg=bg)
    btn_frame.pack(fill="both", expand=True)
    for opt in options:
        is_rec = opt.recommended
        row = tk.Frame(btn_frame, bg=card, padx=6, pady=6)
        row.pack(fill="x", pady=3)
        tk.Button(
            row,
            text=opt.display_title(),
            font=btn_font,
            command=lambda o=opt: choose(o),
            bg=rec_bg if is_rec else btn_bg,
            fg=rec_fg if is_rec else fg,
            activebackground=accent if is_rec else "#475569",
            activeforeground=rec_fg if is_rec else fg,
            relief="flat",
            bd=0,
            padx=10,
            pady=8,
            cursor="hand2",
            anchor="w",
            justify="left",
            wraplength=700,
        ).pack(fill="x")
        if opt.description:
            tk.Label(
                row,
                text=opt.description,
                font=desc_font,
                bg=card,
                fg=muted,
                anchor="w",
                justify="left",
                wraplength=700,
            ).pack(fill="x", padx=4)

    footer = tk.Frame(outer, bg=bg)
    footer.pack(fill="x", pady=(10, 0))
    status = tk.StringVar(value="点选项会把对应字符发回 Codex 窗口；Esc 取消")
    tk.Label(footer, textvariable=status, font=desc_font, bg=bg, fg=muted, anchor="w").pack(
        side="left", fill="x", expand=True
    )
    tk.Button(
        footer,
        text="取消",
        font=desc_font,
        command=on_escape,
        bg=cancel_bg,
        fg=fg,
        relief="flat",
        padx=10,
        pady=4,
        cursor="hand2",
    ).pack(side="right")

    root.bind("<Escape>", on_escape)
    root.bind("<Return>", on_enter)
    root.bind("<Key>", bind_number)

    deadline = time.time() + timeout if timeout and timeout > 0 else None

    def tick() -> None:
        if deadline is None:
            return
        left = deadline - time.time()
        if left <= 0:
            selected["option"] = None
            root.quit()
            return
        status.set(f"点选项发回 Codex 窗口；Esc 取消  |  剩余 {int(left)}s")
        root.after(200, tick)

    if deadline is not None:
        root.after(200, tick)

    root.update_idletasks()
    w = max(root.winfo_width(), 780)
    h = root.winfo_height()
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    x, y = max((sw - w) // 2, 0), max((sh - h) // 4, 0)
    root.geometry(f"{w}x{h}+{x}+{y}")
    root.lift()
    root.focus_force()
    root.protocol("WM_DELETE_WINDOW", on_escape)
    root.mainloop()
    try:
        root.destroy()
    except Exception:
        pass
    return selected["option"]


def run_once(args: argparse.Namespace) -> int:
    win = pick_codex_window(
        prefer_hwnd=int(args.hwnd or 0),
        prefer_substr=args.prefer or "",
        require_action=bool(args.action_required_only),
    )
    if not win:
        print("error: no Codex/Terminal window found", file=sys.stderr)
        return 2

    if args.list_only:
        wins = list_candidate_windows()
        fg = get_foreground_hwnd()
        rows = []
        for w in wins:
            w.score = score_window(w, prefer_hwnd=int(args.hwnd or 0), prefer_substr=args.prefer or "")
            if w.hwnd == fg:
                w.score += 80
            rows.append(w)
        rows.sort(key=lambda x: x.score, reverse=True)
        print(
            json.dumps(
                [
                    {
                        "hwnd": w.hwnd,
                        "pid": w.pid,
                        "title": w.title,
                        "class": w.class_name,
                        "rect": w.rect,
                        "onscreen": w.onscreen,
                        "action_required": w.action_required,
                        "score": w.score,
                        "picked": w.hwnd == win.hwnd,
                    }
                    for w in rows
                ],
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    out_img = Path(args.image_out or (_HERE / "last_capture.png"))
    try:
        capture_window_image(win.hwnd, out_img)
    except Exception as exc:
        print(f"error: capture failed: {exc}", file=sys.stderr)
        return 2

    explicit: List[Option] = []
    for token in args.option or []:
        from popup import parse_option_token

        explicit.append(parse_option_token(token))

    options, meta = build_options(win, out_img, explicit, prefer_substr=args.prefer or win.title or "")
    prompt = args.prompt or (
        f"已捕捉正在运行的 Codex 窗口。\n{meta}\n请用鼠标选择要发回的选项："
    )

    if args.auto_select is not None:
        from popup import find_option

        try:
            opt = find_option(options, args.auto_select)
        except KeyError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    elif args.headless_check:
        print(
            json.dumps(
                {
                    "window": {
                        "hwnd": win.hwnd,
                        "title": win.title,
                        "action_required": win.action_required,
                    },
                    "image": str(out_img),
                    "prompt": prompt,
                    "options": [o.__dict__ for o in options],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    else:
        opt = show_capture_popup(
            title=args.title or "Codex 窗口捕捉确认",
            prompt=prompt,
            options=options,
            image_path=out_img,
            timeout=float(args.timeout or 0),
        )
        if opt is None:
            print("cancelled", file=sys.stderr)
            return 1

    send_key = args.send_key if args.send_key is not None else opt.id
    if str(send_key).lower() in {"enter", "return", "cr"}:
        send_key = "\n"
    if not args.no_inject:
        try:
            send_text_to_hwnd(win.hwnd, str(send_key), press_enter=bool(args.enter))
        except Exception as exc:
            print(f"error: inject failed: {exc}", file=sys.stderr)
            print(format_result(opt, args.format))
            return 3

    print(format_result(opt, args.format))
    return 0


def run_watch(args: argparse.Namespace) -> int:
    """Poll for Action Required windows and open capture popup."""
    seen = set()
    interval = max(float(args.interval or 1.5), 0.4)
    print(
        json.dumps(
            {
                "watching": True,
                "interval": interval,
                "action_required_only": True,
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    while True:
        win = pick_codex_window(require_action=True)
        key = None
        if win:
            key = (win.hwnd, win.title)
            if key not in seen:
                seen.add(key)
                print(
                    json.dumps(
                        {
                            "event": "action_required",
                            "hwnd": win.hwnd,
                            "title": win.title,
                        },
                        ensure_ascii=False,
                    ),
                    flush=True,
                )
                # run one capture cycle for this window
                ns = argparse.Namespace(**vars(args))
                ns.hwnd = win.hwnd
                ns.action_required_only = False
                ns.list_only = False
                ns.headless_check = False
                ns.auto_select = args.auto_select
                code = run_once(ns)
                print(
                    json.dumps({"event": "handled", "exit": code, "hwnd": win.hwnd}, ensure_ascii=False),
                    flush=True,
                )
                if args.once:
                    return code
        # expire seen entries for windows no longer action-required
        active = set()
        for w in list_candidate_windows():
            if w.action_required:
                active.add((w.hwnd, w.title))
        seen = {k for k in seen if k in active}
        time.sleep(interval)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Capture live Codex/Terminal window, choose option by mouse, inject key back."
    )
    p.add_argument("--list", dest="list_only", action="store_true", help="List candidate windows")
    p.add_argument("--watch", action="store_true", help="Watch for Action Required titles")
    p.add_argument("--once", action="store_true", help="With --watch, handle one event then exit")
    p.add_argument("--interval", type=float, default=1.5, help="Watch poll interval seconds")
    p.add_argument("--hwnd", type=int, default=0, help="Prefer this window handle")
    p.add_argument("--prefer", default="", help="Prefer window title substring")
    p.add_argument("--action-required-only", action="store_true", help="Only windows with Action Required title")
    p.add_argument("--title", default="Codex 窗口捕捉确认")
    p.add_argument("--prompt", default="")
    p.add_argument("--option", "-o", action="append", default=[])
    p.add_argument("--image-out", default="", help="Screenshot output path")
    p.add_argument("--format", choices=("id", "label", "json"), default="json")
    p.add_argument("--timeout", type=float, default=0.0)
    p.add_argument("--auto-select", default=None)
    p.add_argument("--headless-check", action="store_true")
    p.add_argument("--no-inject", action="store_true", help="Do not send key to Codex window")
    p.add_argument("--send-key", default=None, help="Override injected key/text")
    p.add_argument("--enter", action="store_true", help="Press Enter after sending key")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.watch:
            return run_watch(args)
        return run_once(args)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
