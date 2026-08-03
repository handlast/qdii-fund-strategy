"""Codex numbered-option confirmation popup for Windows.

Shows an always-on-top window with mouse-clickable options (1/2/3...).
Prints the selected option id to stdout for the calling Codex agent.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import dataclass
from typing import Iterable, List, Optional, Sequence, Tuple


@dataclass(frozen=True)
class Option:
    id: str
    label: str
    description: str = ""
    recommended: bool = False

    def display_title(self) -> str:
        mark = "  ★ 推荐" if self.recommended else ""
        return f"{self.id}. {self.label}{mark}"


def parse_option_token(token: str) -> Option:
    """Parse 'id|label' or 'id|label|description' or 'id:label'."""
    text = token.strip()
    if not text:
        raise ValueError("empty option")

    recommended = False
    if text.startswith("!") or text.startswith("*"):
        recommended = True
        text = text[1:].lstrip()

    sep = "|" if "|" in text else (":" if ":" in text else None)
    if sep is None:
        # bare label -> use sequential later; treat whole as id+label
        return Option(id=text, label=text, recommended=recommended)

    parts = text.split(sep)
    if len(parts) == 1:
        return Option(id=parts[0].strip(), label=parts[0].strip(), recommended=recommended)
    opt_id = parts[0].strip()
    label = parts[1].strip() or opt_id
    description = sep.join(parts[2:]).strip() if len(parts) > 2 else ""
    if not opt_id:
        raise ValueError(f"option missing id: {token!r}")
    return Option(id=opt_id, label=label, description=description, recommended=recommended)


def normalize_options(options: Sequence[Option]) -> List[Option]:
    if not options:
        raise ValueError("at least one option is required")
    seen = set()
    out: List[Option] = []
    for idx, opt in enumerate(options, start=1):
        oid = opt.id or str(idx)
        if oid in seen:
            raise ValueError(f"duplicate option id: {oid}")
        seen.add(oid)
        out.append(
            Option(
                id=oid,
                label=opt.label or oid,
                description=opt.description,
                recommended=opt.recommended,
            )
        )
    if not any(o.recommended for o in out):
        # first option is soft-default for Enter key
        first = out[0]
        out[0] = Option(
            id=first.id,
            label=first.label,
            description=first.description,
            recommended=True,
        )
    return out


def load_payload_from_json(data: dict) -> Tuple[str, str, List[Option]]:
    title = str(data.get("title") or "Codex 需要你确认")
    prompt = str(data.get("prompt") or data.get("question") or "请选择一个选项：")
    raw_opts = data.get("options") or []
    options: List[Option] = []
    for i, item in enumerate(raw_opts, start=1):
        if isinstance(item, str):
            options.append(parse_option_token(item))
            continue
        if not isinstance(item, dict):
            raise ValueError(f"invalid option entry: {item!r}")
        oid = str(item.get("id") or item.get("value") or i)
        label = str(item.get("label") or item.get("text") or oid)
        desc = str(item.get("description") or item.get("desc") or "")
        rec = bool(item.get("recommended") or item.get("default") or False)
        options.append(Option(id=oid, label=label, description=desc, recommended=rec))
    return title, prompt, normalize_options(options)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="codex_option_popup",
        description="Popup numbered options for human confirmation; print selection to stdout.",
    )
    p.add_argument("--title", default="Codex 需要你确认", help="Window title")
    p.add_argument("--prompt", "-p", default="请选择一个选项：", help="Question / prompt text")
    p.add_argument(
        "--option",
        "-o",
        action="append",
        default=[],
        help="Option as id|label or id|label|description. Prefix with ! for recommended.",
    )
    p.add_argument(
        "--json",
        "-j",
        default=None,
        help="JSON string or path to JSON file with title/prompt/options",
    )
    p.add_argument(
        "--stdin-json",
        action="store_true",
        help="Read JSON payload from stdin",
    )
    p.add_argument(
        "--format",
        choices=("id", "label", "json"),
        default="id",
        help="Stdout format (default: id)",
    )
    p.add_argument(
        "--timeout",
        type=float,
        default=0.0,
        help="Auto-cancel after N seconds (0 = no timeout)",
    )
    p.add_argument(
        "--auto-select",
        default=None,
        help="Non-interactive: immediately select this option id (for tests/automation)",
    )
    p.add_argument(
        "--headless-check",
        action="store_true",
        help="Validate args/payload only; do not open GUI",
    )
    return p


def resolve_payload(args: argparse.Namespace) -> Tuple[str, str, List[Option]]:
    if args.stdin_json:
        raw = sys.stdin.read()
        data = json.loads(raw)
        return load_payload_from_json(data)

    if args.json:
        src = args.json
        if os.path.isfile(src):
            with open(src, "r", encoding="utf-8") as f:
                data = json.load(f)
        else:
            data = json.loads(src)
        return load_payload_from_json(data)

    options = [parse_option_token(t) for t in args.option]
    return args.title, args.prompt, normalize_options(options)


def format_result(opt: Option, fmt: str) -> str:
    if fmt == "id":
        return opt.id
    if fmt == "label":
        return opt.label
    return json.dumps(
        {
            "id": opt.id,
            "label": opt.label,
            "description": opt.description,
            "recommended": opt.recommended,
        },
        ensure_ascii=False,
    )


def find_option(options: Sequence[Option], key: str) -> Option:
    key = str(key).strip()
    for opt in options:
        if opt.id == key:
            return opt
    # allow 1-based index
    if key.isdigit():
        idx = int(key) - 1
        if 0 <= idx < len(options):
            return options[idx]
    raise KeyError(f"unknown option: {key}")


def show_popup(
    title: str,
    prompt: str,
    options: Sequence[Option],
    timeout: float = 0.0,
) -> Optional[Option]:
    import tkinter as tk
    from tkinter import font as tkfont

    selected: dict = {"option": None}

    root = tk.Tk()
    root.title(title)
    root.attributes("-topmost", True)
    try:
        root.attributes("-toolwindow", False)
    except tk.TclError:
        pass
    root.resizable(False, False)

    # colors
    bg = "#0f172a"
    card = "#1e293b"
    fg = "#e2e8f0"
    muted = "#94a3b8"
    accent = "#38bdf8"
    btn_bg = "#334155"
    btn_hover = "#475569"
    rec_bg = "#0ea5e9"
    rec_fg = "#0f172a"
    cancel_bg = "#7f1d1d"

    root.configure(bg=bg)

    outer = tk.Frame(root, bg=bg, padx=18, pady=16)
    outer.pack(fill="both", expand=True)

    title_font = tkfont.Font(family="Microsoft YaHei UI", size=13, weight="bold")
    body_font = tkfont.Font(family="Microsoft YaHei UI", size=11)
    desc_font = tkfont.Font(family="Microsoft YaHei UI", size=9)
    btn_font = tkfont.Font(family="Microsoft YaHei UI", size=11, weight="bold")

    tk.Label(outer, text=title, font=title_font, bg=bg, fg=accent, anchor="w").pack(
        fill="x", pady=(0, 8)
    )
    prompt_box = tk.Label(
        outer,
        text=prompt,
        font=body_font,
        bg=card,
        fg=fg,
        anchor="w",
        justify="left",
        wraplength=520,
        padx=12,
        pady=10,
    )
    prompt_box.pack(fill="x", pady=(0, 12))

    btn_frame = tk.Frame(outer, bg=bg)
    btn_frame.pack(fill="both", expand=True)

    def choose(opt: Option) -> None:
        selected["option"] = opt
        root.quit()

    def on_enter(_event=None) -> None:
        for opt in options:
            if opt.recommended:
                choose(opt)
                return
        if options:
            choose(options[0])

    def on_escape(_event=None) -> None:
        selected["option"] = None
        root.quit()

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

    buttons: List[tk.Button] = []
    for opt in options:
        is_rec = opt.recommended
        row = tk.Frame(btn_frame, bg=card, padx=8, pady=8)
        row.pack(fill="x", pady=4)

        def make_cmd(o: Option = opt):
            return lambda: choose(o)

        b = tk.Button(
            row,
            text=opt.display_title(),
            font=btn_font,
            command=make_cmd(),
            bg=rec_bg if is_rec else btn_bg,
            fg=rec_fg if is_rec else fg,
            activebackground=accent if is_rec else btn_hover,
            activeforeground=rec_fg if is_rec else fg,
            relief="flat",
            bd=0,
            padx=12,
            pady=10,
            cursor="hand2",
            anchor="w",
            justify="left",
            wraplength=480,
        )
        b.pack(fill="x")
        buttons.append(b)
        if opt.description:
            tk.Label(
                row,
                text=opt.description,
                font=desc_font,
                bg=card,
                fg=muted,
                anchor="w",
                justify="left",
                wraplength=500,
            ).pack(fill="x", padx=4, pady=(4, 0))

    footer = tk.Frame(outer, bg=bg)
    footer.pack(fill="x", pady=(12, 0))
    hint = "点击选项，或按数字键 1-9；Enter=推荐项；Esc=取消"
    status_var = tk.StringVar(value=hint)
    tk.Label(footer, textvariable=status_var, font=desc_font, bg=bg, fg=muted, anchor="w").pack(
        side="left", fill="x", expand=True
    )
    tk.Button(
        footer,
        text="取消",
        font=desc_font,
        command=on_escape,
        bg=cancel_bg,
        fg=fg,
        activebackground="#991b1b",
        activeforeground=fg,
        relief="flat",
        padx=10,
        pady=4,
        cursor="hand2",
    ).pack(side="right")

    root.bind("<Escape>", on_escape)
    root.bind("<Return>", on_enter)
    root.bind("<Key>", bind_number)

    # center window
    root.update_idletasks()
    w = max(root.winfo_width(), 560)
    h = root.winfo_height()
    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    x = max((sw - w) // 2, 0)
    y = max((sh - h) // 3, 0)
    root.geometry(f"{w}x{h}+{x}+{y}")
    root.lift()
    root.focus_force()
    try:
        root.attributes("-topmost", True)
    except tk.TclError:
        pass

    deadline = time.time() + timeout if timeout and timeout > 0 else None

    def tick() -> None:
        if deadline is None:
            return
        left = deadline - time.time()
        if left <= 0:
            selected["option"] = None
            status_var.set("已超时，自动取消")
            root.quit()
            return
        status_var.set(f"{hint}  |  剩余 {int(left)}s")
        root.after(200, tick)

    if deadline is not None:
        root.after(200, tick)

    root.protocol("WM_DELETE_WINDOW", on_escape)
    root.mainloop()
    try:
        root.destroy()
    except tk.TclError:
        pass
    return selected["option"]


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        title, prompt, options = resolve_payload(args)
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.headless_check:
        print(
            json.dumps(
                {
                    "title": title,
                    "prompt": prompt,
                    "options": [o.__dict__ for o in options],
                },
                ensure_ascii=False,
            )
        )
        return 0

    if args.auto_select is not None:
        try:
            opt = find_option(options, args.auto_select)
        except KeyError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print(format_result(opt, args.format))
        return 0

    # Allow CI/sandbox to skip GUI if DISPLAY-like not available — still try on Windows.
    try:
        opt = show_popup(title, prompt, options, timeout=args.timeout)
    except Exception as exc:  # noqa: BLE001
        print(f"error: failed to open popup: {exc}", file=sys.stderr)
        return 2

    if opt is None:
        print("cancelled", file=sys.stderr)
        return 1

    print(format_result(opt, args.format))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
