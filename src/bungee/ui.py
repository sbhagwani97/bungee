from __future__ import annotations

import argparse
import ctypes
import math
import os
from pathlib import Path
import queue
import re
import shutil
import sys
import threading
import time
import tkinter as tk

from PIL import Image, ImageDraw, ImageTk

from .capture import enable_dpi_awareness
from .config import Config
from .executor import execute_action, speak_windows
from .instant import match_instant_command
from .planner import run_agent_task
from .safety import StopSignal
from .voice import HotkeyController, LocalTranscriber, PushToTalkRecorder

_RICH_TAG_RE = re.compile(r"\[/?[a-zA-Z0-9_ =#-]+\]")
_SWITCH_RE = re.compile(
    r"^(?:/|switch(?:\s+backend)?\s+to\s+|use\s+)(claude|gemini|codex)(?:\s+([a-z0-9._-]+))?\.?$",
    re.I,
)
_PLACEHOLDER = "Speak with Ctrl+Space, or type a task..."

THEMES: dict[str, dict[str, str]] = {
    "daylight": {
        "surface": "#F8FAFC",
        "border": "#CFDCE8",
        "divider": "#DCE6F0",
        "ink": "#0F2942",
        "muted": "#4E657A",
        "well": "#EEF3F8",
        "log_bg": "#F1F5F9",
        "log_ink": "#334E68",
        "gem_bg": "#E2F2F6",
        "gem_ink": "#0B5D73",
        "gem_accent": "#0E7490",
        "cla_bg": "#F0E8F5",
        "cla_ink": "#6D4C7D",
        "cla_accent": "#6D4C7D",
        "live_bg": "#DCFCE7",
        "live_ink": "#15803D",
        "dry_bg": "#FEF3C7",
        "dry_ink": "#B45309",
        "stop_bg": "#FDECEC",
        "stop_ink": "#C83E37",
        "safety_bg": "#FFFBEB",
        "safety_border": "#F59E0B",
        "allow_bg": "#0F2942",
        "allow_fg": "#FFFFFF",
    },
    "twilight": {
        "surface": "#121E30",
        "border": "#253B56",
        "divider": "#233852",
        "ink": "#F1F5F9",
        "muted": "#94B0C9",
        "well": "#192B44",
        "log_bg": "#0D1726",
        "log_ink": "#CBD8E6",
        "gem_bg": "#123C4D",
        "gem_ink": "#67E8F9",
        "gem_accent": "#0E7490",
        "cla_bg": "#312345",
        "cla_ink": "#D8B4FE",
        "cla_accent": "#7E57C2",
        "live_bg": "#123828",
        "live_ink": "#86EFAC",
        "dry_bg": "#3D2B12",
        "dry_ink": "#FCD34D",
        "stop_bg": "#3B181C",
        "stop_ink": "#FCA5A5",
        "safety_bg": "#2B2111",
        "safety_border": "#D97706",
        "allow_bg": "#0E7490",
        "allow_fg": "#FFFFFF",
    },
}


def _strip_rich(msg: str) -> str:
    return _RICH_TAG_RE.sub("", msg)


def _find_asset(filename: str) -> Path | None:
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass))
    here = Path(__file__).resolve()
    if len(here.parents) > 2:
        candidates.append(here.parents[2])
    candidates.append(Path.cwd())
    for base in candidates:
        p = base / "assets" / filename
        if p.exists():
            return p
    return None


def _apply_win11_rounded_corners(root: tk.Tk) -> None:
    """Ask Windows 11 DWM for native anti-aliased rounded corners on the frameless window."""
    if os.name != "nt":
        return
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
        DWMWA_WINDOW_CORNER_PREFERENCE = 33
        DWMWCP_ROUND = ctypes.c_int(2)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(DWMWCP_ROUND), ctypes.sizeof(DWMWCP_ROUND)
        )
    except Exception:
        pass


def _make_rounded_logo(size: int) -> ImageTk.PhotoImage | None:
    logo_path = _find_asset("bungee-logo.png")
    if logo_path is None:
        return None
    try:
        src = Image.open(logo_path).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
        mask = Image.new("L", (size, size), 0)
        draw = ImageDraw.Draw(mask)
        draw.rounded_rectangle((0, 0, size - 1, size - 1), radius=size // 3, fill=255)
        src.putalpha(mask)
        return ImageTk.PhotoImage(src)
    except Exception:
        return None


class BungeeOverlayApp:
    """Refract-branded floating Windows spotlight dock & contextual drawer for BUNGEE."""

    def __init__(self, config: Config, *, theme: str = "daylight") -> None:
        enable_dpi_awareness()
        self.config = config
        self.theme_name = theme if theme in THEMES else "daylight"
        self.view_state = "idle"  # "idle" | "listening" | "acting" | "safety" | "mini"
        self.stop_signal = StopSignal()
        self.recorder = PushToTalkRecorder()
        self.transcriber = LocalTranscriber(model_size=config.whisper_model, language=config.language)
        self.busy_lock = threading.Lock()
        self._ui_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._drag_x = 0
        self._drag_y = 0
        self._wave_phase = 0.0
        self._wave_running = False
        self._placeholder_active = True
        self._pending_confirm: tuple[threading.Event, dict[str, bool]] | None = None

        self.root = tk.Tk()
        self.root.title("bungee")
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.97)
        self.root.overrideredirect(True)

        ico_path = _find_asset("bungee-logo.ico")
        if ico_path is not None:
            try:
                self.root.iconbitmap(str(ico_path))
            except Exception:
                pass

        self._logo_img = _make_rounded_logo(26)
        self._mini_logo_img = _make_rounded_logo(20)

        self._build_ui()
        self._apply_theme()
        self._set_view("idle")
        self._position_bottom_center()
        _apply_win11_rounded_corners(self.root)

        self.hotkeys = HotkeyController(
            self.config.hotkey,
            on_ptt_start=lambda: self._post("ptt_start", None),
            on_ptt_stop=lambda: self._post("ptt_stop", None),
            on_emergency_stop=lambda: self._post("emergency_stop", None),
        )
        self.hotkeys.start()

        threading.Thread(target=self._preload_whisper, daemon=True).start()
        self.root.after(40, self._drain_queue)

    @property
    def t(self) -> dict[str, str]:
        return THEMES[self.theme_name]

    def _post(self, event: str, payload: object) -> None:
        self._ui_queue.put((event, payload))

    def _preload_whisper(self) -> None:
        try:
            self.transcriber.load()
            self._post("log", f"Local Whisper ({self.config.whisper_model}) ready.")
        except Exception as exc:
            self._post("log", f"Whisper error: {exc}")

    def _position_bottom_center(self) -> None:
        self.root.update_idletasks()
        w = self.root.winfo_reqwidth()
        h = self.root.winfo_reqheight()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(20, (sw - w) // 2)
        y = max(20, sh - h - 78)
        self.root.geometry(f"+{x}+{y}")

    def _start_drag(self, event: tk.Event) -> None:
        self._drag_x = event.x
        self._drag_y = event.y

    def _on_drag(self, event: tk.Event) -> None:
        x = self.root.winfo_x() + (event.x - self._drag_x)
        y = self.root.winfo_y() + (event.y - self._drag_y)
        self.root.geometry(f"+{x}+{y}")

    def _bind_drag(self, widget: tk.Widget) -> None:
        widget.bind("<ButtonPress-1>", self._start_drag)
        widget.bind("<B1-Motion>", self._on_drag)

    def _build_ui(self) -> None:
        # Outer border frame
        self.frame_border = tk.Frame(self.root, padx=1, pady=1)
        self.frame_border.pack(fill="both", expand=True)

        self.container = tk.Frame(self.frame_border)
        self.container.pack(fill="both", expand=True)

        # ---- MINI TUCKED PILL ----
        self.mini_bar = tk.Frame(self.container, padx=12, pady=7, cursor="hand2")
        if self._mini_logo_img is not None:
            self.mini_logo_lbl = tk.Label(self.mini_bar, image=self._mini_logo_img, cursor="hand2")
            self.mini_logo_lbl.pack(side="left", padx=(0, 7))
            self.mini_logo_lbl.bind("<Button-1>", lambda _e: self._set_view("idle"))

        self.mini_wordmark = tk.Label(
            self.mini_bar, text="bungee", font=("Segoe UI", 10, "bold"), cursor="hand2"
        )
        self.mini_wordmark.pack(side="left", padx=(0, 8))
        self.mini_wordmark.bind("<Button-1>", lambda _e: self._set_view("idle"))

        self.mini_backend_lbl = tk.Label(
            self.mini_bar, text="Gemini", font=("Segoe UI", 8, "bold"), padx=7, pady=2, cursor="hand2"
        )
        self.mini_backend_lbl.pack(side="left", padx=(0, 8))
        self.mini_backend_lbl.bind("<Button-1>", lambda _e: self._set_view("idle"))

        self.mini_hint_lbl = tk.Label(
            self.mini_bar, text=self.config.hotkey.upper(), font=("Consolas", 8), cursor="hand2"
        )
        self.mini_hint_lbl.pack(side="left")
        self.mini_hint_lbl.bind("<Button-1>", lambda _e: self._set_view("idle"))
        self.mini_bar.bind("<Button-1>", lambda _e: self._set_view("idle"))

        # ---- FULL BRANDED DOCK ----
        self.full_wrap = tk.Frame(self.container)

        # Main horizontal spotlight bar
        self.dock_bar = tk.Frame(self.full_wrap, padx=12, pady=8)
        self.dock_bar.pack(fill="x")

        # Left Brand Anchor (draggable)
        self.brand_box = tk.Frame(self.dock_bar, cursor="fleur")
        self.brand_box.pack(side="left", padx=(0, 10))
        self._bind_drag(self.brand_box)

        if self._logo_img is not None:
            self.logo_lbl = tk.Label(self.brand_box, image=self._logo_img, cursor="fleur")
            self.logo_lbl.pack(side="left", padx=(0, 7))
            self._bind_drag(self.logo_lbl)

        self.wordmark_lbl = tk.Label(
            self.brand_box, text="bungee", font=("Segoe UI", 11, "bold"), cursor="fleur"
        )
        self.wordmark_lbl.pack(side="left")
        self._bind_drag(self.wordmark_lbl)

        self.brand_divider = tk.Frame(self.dock_bar, width=1, height=22)
        self.brand_divider.pack(side="left", padx=(0, 10))

        # Circular Mic Button (Canvas-drawn crisp vector mic)
        self.mic_canvas = tk.Canvas(self.dock_bar, width=34, height=34, highlightthickness=0, bd=0, cursor="hand2")
        self.mic_canvas.pack(side="left", padx=(0, 10))
        self.mic_canvas.bind("<ButtonPress-1>", lambda _e: self._on_ptt_start())
        self.mic_canvas.bind("<ButtonRelease-1>", lambda _e: self._on_ptt_stop())

        # Inline Command Input
        self.entry = tk.Entry(
            self.dock_bar,
            bd=0,
            font=("Segoe UI", 10),
            width=30,
        )
        self.entry.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.entry.insert(0, _PLACEHOLDER)
        self.entry.bind("<FocusIn>", self._on_entry_focus_in)
        self.entry.bind("<FocusOut>", self._on_entry_focus_out)
        self.entry.bind("<Return>", self._on_submit_text)

        # Dual Subscription Segmented Switcher (Gemini | Claude)
        self.backend_well = tk.Frame(self.dock_bar, padx=3, pady=3)
        self.backend_well.pack(side="left", padx=(0, 8))

        self.gemini_btn = tk.Button(
            self.backend_well,
            text="Gemini",
            command=lambda: self._switch_backend("gemini"),
            bd=0,
            font=("Segoe UI", 9, "bold"),
            padx=9,
            pady=3,
            cursor="hand2",
        )
        self.gemini_btn.pack(side="left")

        self.claude_btn = tk.Button(
            self.backend_well,
            text="Claude",
            command=lambda: self._switch_backend("claude"),
            bd=0,
            font=("Segoe UI", 9, "bold"),
            padx=9,
            pady=3,
            cursor="hand2",
        )
        self.claude_btn.pack(side="left", padx=(2, 0))

        # Live / Dry-run Pill
        self.mode_btn = tk.Button(
            self.dock_bar,
            text="Live",
            command=self._toggle_dry_run,
            bd=0,
            font=("Segoe UI", 9, "bold"),
            padx=9,
            pady=4,
            cursor="hand2",
        )
        self.mode_btn.pack(side="left", padx=(0, 6))

        # Daylight / Twilight Theme Toggle
        self.theme_btn = tk.Button(
            self.dock_bar,
            text="D",
            command=self._toggle_theme,
            bd=0,
            font=("Segoe UI", 9, "bold"),
            padx=7,
            pady=4,
            cursor="hand2",
        )
        self.theme_btn.pack(side="left", padx=(0, 4))

        # Tuck into Mini Pill
        self.mini_btn = tk.Button(
            self.dock_bar,
            text="−",
            command=lambda: self._set_view("mini"),
            bd=0,
            font=("Segoe UI", 11, "bold"),
            padx=6,
            pady=1,
            cursor="hand2",
        )
        self.mini_btn.pack(side="left")

        # Close
        self.close_btn = tk.Button(
            self.dock_bar,
            text="×",
            command=self._quit,
            bd=0,
            font=("Segoe UI", 11, "bold"),
            padx=6,
            pady=1,
            cursor="hand2",
        )
        self.close_btn.pack(side="left")

        # ---- CONTEXTUAL DRAWER (hidden when idle) ----
        self.drawer_sep = tk.Frame(self.full_wrap, height=1)
        self.drawer = tk.Frame(self.full_wrap, padx=14, pady=10)

        # View 1: Listening (Elastic Bungee Cord Wave)
        self.view_listening = tk.Frame(self.drawer)
        top_listen = tk.Frame(self.view_listening)
        top_listen.pack(fill="x", pady=(0, 6))
        self.listen_title = tk.Label(
            top_listen, text="Listening with local Whisper...", font=("Segoe UI", 9, "bold")
        )
        self.listen_title.pack(side="left")
        self.listen_hint = tk.Label(
            top_listen, text=f"release {self.config.hotkey.upper()} to run", font=("Consolas", 8)
        )
        self.listen_hint.pack(side="right")

        self.wave_canvas = tk.Canvas(self.view_listening, height=30, highlightthickness=0, bd=0)
        self.wave_canvas.pack(fill="x")

        # View 2: Acting + Activity Log
        self.view_acting = tk.Frame(self.drawer)
        act_hdr = tk.Frame(self.view_acting)
        act_hdr.pack(fill="x", pady=(0, 6))

        self.act_backend_pill = tk.Label(act_hdr, text="Gemini", font=("Segoe UI", 8, "bold"), padx=8, pady=2)
        self.act_backend_pill.pack(side="left", padx=(0, 8))

        self.act_status_lbl = tk.Label(act_hdr, text="Ready", font=("Segoe UI", 9, "bold"))
        self.act_status_lbl.pack(side="left")

        self.hide_drawer_btn = tk.Button(
            act_hdr,
            text="Hide",
            command=lambda: self._set_view("idle"),
            bd=0,
            font=("Segoe UI", 8),
            padx=8,
            pady=2,
            cursor="hand2",
        )
        self.hide_drawer_btn.pack(side="right", padx=(6, 0))

        self.stop_btn = tk.Button(
            act_hdr,
            text="Stop (Esc x2)",
            command=self._on_emergency_stop,
            bd=0,
            font=("Segoe UI", 8, "bold"),
            padx=9,
            pady=2,
            cursor="hand2",
        )
        self.stop_btn.pack(side="right")

        self.log_box = tk.Text(
            self.view_acting,
            height=5,
            bd=0,
            font=("Consolas", 8),
            wrap="word",
            state="disabled",
            padx=10,
            pady=7,
        )
        self.log_box.pack(fill="x")

        # View 3: Branded Safety Gate Drawer
        self.view_safety = tk.Frame(self.drawer, padx=10, pady=8)
        self.safety_title = tk.Label(
            self.view_safety,
            text="Bungee safety check — confirm action",
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        )
        self.safety_title.pack(fill="x")

        self.safety_detail = tk.Label(
            self.view_safety,
            text="",
            font=("Segoe UI", 9),
            anchor="w",
            wraplength=520,
            justify="left",
        )
        self.safety_detail.pack(fill="x", pady=(2, 8))

        safety_btns = tk.Frame(self.view_safety)
        safety_btns.pack(fill="x")
        self.safety_btns_frame = safety_btns

        self.allow_btn = tk.Button(
            safety_btns,
            text="Allow action",
            command=lambda: self._resolve_confirm(True),
            bd=0,
            font=("Segoe UI", 9, "bold"),
            padx=12,
            pady=4,
            cursor="hand2",
        )
        self.allow_btn.pack(side="right")

        self.deny_btn = tk.Button(
            safety_btns,
            text="Cancel",
            command=lambda: self._resolve_confirm(False),
            bd=0,
            font=("Segoe UI", 9),
            padx=12,
            pady=4,
            cursor="hand2",
        )
        self.deny_btn.pack(side="right", padx=(0, 8))

    def _draw_mic_button(self, listening: bool = False) -> None:
        c = self.mic_canvas
        c.delete("all")
        t = self.t
        c.configure(bg=t["surface"])
        if listening:
            fill = t["stop_ink"]
        else:
            fill = t["gem_accent"] if self.config.backend == "gemini" else t["cla_accent"]
        c.create_oval(2, 2, 32, 32, fill=fill, outline="")
        # Crisp vector microphone icon
        c.create_rectangle(14, 9, 20, 19, fill="", outline="#FFFFFF", width=1.8)
        c.create_arc(11, 13, 23, 23, start=180, extent=180, style="arc", outline="#FFFFFF", width=1.8)
        c.create_line(17, 23, 17, 26, fill="#FFFFFF", width=1.8)

    def _apply_theme(self) -> None:
        t = self.t
        is_gem = self.config.backend == "gemini"

        self.root.configure(bg=t["border"])
        self.frame_border.configure(bg=t["border"])
        self.container.configure(bg=t["surface"])

        # Mini pill
        self.mini_bar.configure(bg=t["surface"])
        if hasattr(self, "mini_logo_lbl"):
            self.mini_logo_lbl.configure(bg=t["surface"])
        self.mini_wordmark.configure(bg=t["surface"], fg=t["ink"])
        self.mini_backend_lbl.configure(
            text="Gemini" if is_gem else "Claude",
            bg=t["gem_bg"] if is_gem else t["cla_bg"],
            fg=t["gem_ink"] if is_gem else t["cla_ink"],
        )
        self.mini_hint_lbl.configure(bg=t["surface"], fg=t["muted"])

        # Full dock
        self.full_wrap.configure(bg=t["surface"])
        self.dock_bar.configure(bg=t["surface"])
        self.brand_box.configure(bg=t["surface"])
        if hasattr(self, "logo_lbl"):
            self.logo_lbl.configure(bg=t["surface"])
        self.wordmark_lbl.configure(bg=t["surface"], fg=t["ink"])
        self.brand_divider.configure(bg=t["divider"])

        self._draw_mic_button(listening=self.view_state == "listening")

        self.entry.configure(
            bg=t["surface"],
            fg=t["muted"] if self._placeholder_active else t["ink"],
            insertbackground=t["gem_accent"],
        )

        self.backend_well.configure(bg=t["well"])
        self.gemini_btn.configure(
            bg=t["gem_bg"] if is_gem else t["well"],
            fg=t["gem_ink"] if is_gem else t["muted"],
            activebackground=t["gem_bg"],
            activeforeground=t["gem_ink"],
        )
        self.claude_btn.configure(
            bg=t["cla_bg"] if not is_gem else t["well"],
            fg=t["cla_ink"] if not is_gem else t["muted"],
            activebackground=t["cla_bg"],
            activeforeground=t["cla_ink"],
        )

        self.mode_btn.configure(
            text="Dry-run" if self.config.dry_run else "Live",
            bg=t["dry_bg"] if self.config.dry_run else t["live_bg"],
            fg=t["dry_ink"] if self.config.dry_run else t["live_ink"],
            activebackground=t["dry_bg"] if self.config.dry_run else t["live_bg"],
        )

        self.theme_btn.configure(
            text="Light" if self.theme_name == "daylight" else "Dark",
            bg=t["well"],
            fg=t["muted"],
            activebackground=t["divider"],
            activeforeground=t["ink"],
        )

        for b in (self.mini_btn, self.close_btn):
            b.configure(bg=t["surface"], fg=t["muted"], activebackground=t["well"], activeforeground=t["ink"])

        # Drawer
        self.drawer_sep.configure(bg=t["divider"])
        self.drawer.configure(bg=t["surface"])
        self.view_listening.configure(bg=t["surface"])
        for child in self.view_listening.winfo_children():
            if isinstance(child, tk.Frame):
                child.configure(bg=t["surface"])
        self.listen_title.configure(bg=t["surface"], fg=t["ink"])
        self.listen_hint.configure(bg=t["surface"], fg=t["muted"])
        self.wave_canvas.configure(bg=t["surface"])

        self.view_acting.configure(bg=t["surface"])
        for child in self.view_acting.winfo_children():
            if isinstance(child, tk.Frame):
                child.configure(bg=t["surface"])
        self.act_backend_pill.configure(
            text="Gemini" if is_gem else "Claude",
            bg=t["gem_bg"] if is_gem else t["cla_bg"],
            fg=t["gem_ink"] if is_gem else t["cla_ink"],
        )
        self.act_status_lbl.configure(bg=t["surface"], fg=t["ink"])
        self.hide_drawer_btn.configure(bg=t["well"], fg=t["muted"], activebackground=t["divider"])
        self.stop_btn.configure(bg=t["stop_bg"], fg=t["stop_ink"], activebackground=t["stop_bg"])
        self.log_box.configure(bg=t["log_bg"], fg=t["log_ink"])

        self.view_safety.configure(bg=t["safety_bg"])
        self.safety_title.configure(bg=t["safety_bg"], fg=t["ink"])
        self.safety_detail.configure(bg=t["safety_bg"], fg=t["muted"])
        self.safety_btns_frame.configure(bg=t["safety_bg"])
        self.allow_btn.configure(bg=t["allow_bg"], fg=t["allow_fg"], activebackground=t["allow_bg"])
        self.deny_btn.configure(bg=t["well"], fg=t["muted"], activebackground=t["divider"])

    def _set_view(self, view: str) -> None:
        self.view_state = view
        self.mini_bar.pack_forget()
        self.full_wrap.pack_forget()
        self.drawer_sep.pack_forget()
        self.drawer.pack_forget()
        self.view_listening.pack_forget()
        self.view_acting.pack_forget()
        self.view_safety.pack_forget()

        self._wave_running = False

        if view == "mini":
            self.mini_bar.pack(fill="both", expand=True)
        else:
            self.full_wrap.pack(fill="both", expand=True)
            if view != "idle":
                self.drawer_sep.pack(fill="x")
                self.drawer.pack(fill="x")
                if view == "listening":
                    self.view_listening.pack(fill="x")
                    self._wave_running = True
                    self._animate_wave()
                elif view == "acting":
                    self.view_acting.pack(fill="x")
                elif view == "safety":
                    self.view_safety.pack(fill="x")

        self._draw_mic_button(listening=view == "listening")

    def _animate_wave(self) -> None:
        if not self._wave_running:
            return
        c = self.wave_canvas
        c.delete("all")
        w = max(c.winfo_width(), 520)
        h = 30
        mid = h / 2.0
        color = self.t["gem_accent"] if self.config.backend == "gemini" else self.t["cla_accent"]
        pts: list[float] = []
        steps = 48
        for i in range(steps + 1):
            x = (w * i) / steps
            env = math.sin(math.pi * (i / steps))  # Taut anchor ends, elastic bounce in middle
            y = mid + math.sin(self._wave_phase + i * 0.42) * 10.0 * env
            pts.extend([x, y])
        c.create_line(*pts, fill=color, width=2.2, smooth=True)
        self._wave_phase += 0.35
        self.root.after(35, self._animate_wave)

    def _on_entry_focus_in(self, _event=None) -> None:
        if self._placeholder_active:
            self.entry.delete(0, "end")
            self._placeholder_active = False
            self.entry.configure(fg=self.t["ink"])

    def _on_entry_focus_out(self, _event=None) -> None:
        if not self.entry.get().strip():
            self._placeholder_active = True
            self.entry.insert(0, _PLACEHOLDER)
            self.entry.configure(fg=self.t["muted"])

    def _switch_backend(self, name: str, model: str | None = None) -> None:
        if name == "gemini":
            from .planner import resolve_gemini_api_key

            has_gemini = bool(resolve_gemini_api_key(self.config) or shutil.which("gemini.cmd") or shutil.which("gemini"))
            if not has_gemini:
                self._append_log("No GEMINI_API_KEY saved yet. Run Setup (--setup) to paste your free key.")
                self._set_view("acting")
                return
        else:
            bin_path = shutil.which(f"{name}.cmd") or shutil.which(name)
            if not bin_path:
                self._append_log(f"CLI `{name}` not found on PATH.")
                self._set_view("acting")
                return
        self.config.switch_backend(name, model=model)
        self._apply_theme()
        self._append_log(f"Switched to {self.config.backend} ({self.config.active_model() or 'default'})")
        if self.config.speak_replies:
            speak_windows(f"Switched to {self.config.backend}")

    def _toggle_dry_run(self) -> None:
        self.config.dry_run = not self.config.dry_run
        self._apply_theme()

    def _toggle_theme(self, target: str | None = None) -> None:
        if target in THEMES:
            self.theme_name = target
        else:
            self.theme_name = "twilight" if self.theme_name == "daylight" else "daylight"
        self._apply_theme()

    def _append_log(self, text: str) -> None:
        clean = _strip_rich(text)
        ts = time.strftime("%H:%M:%S")
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"[{ts}] {clean}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _on_ptt_start(self) -> None:
        if self.recorder.start():
            self._set_view("listening")

    def _on_ptt_stop(self) -> None:
        audio = self.recorder.stop()
        if audio.size == 0:
            self._set_view("idle")
            return

        self.act_status_lbl.configure(text="Transcribing...")
        self._set_view("acting")

        def _worker() -> None:
            t0 = time.perf_counter()
            transcript = self.transcriber.transcribe(audio)
            ms = int((time.perf_counter() - t0) * 1000)
            if not transcript:
                self._post("log", "(no speech detected)")
                self._post("status_text", "Ready")
                return
            self._post("log", f"Heard ({ms} ms): {transcript}")
            self._run_text_in_worker(transcript)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_emergency_stop(self) -> None:
        self.stop_signal.trigger()
        self._resolve_confirm(False)
        self.act_status_lbl.configure(text="Stopped (Esc x2)")
        self._append_log("Emergency stop triggered.")

    def _on_submit_text(self, _event=None) -> None:
        if self._placeholder_active:
            return
        text = self.entry.get().strip()
        if not text:
            return
        self.entry.delete(0, "end")
        self._append_log(f"You: {text}")
        threading.Thread(target=self._run_text_in_worker, args=(text,), daemon=True).start()

    def _ask_confirm_from_worker(self, reason: str, action) -> bool:
        done = threading.Event()
        result = {"ok": False}
        self._post("confirm", (reason, action.raw, done, result))
        done.wait()
        return result["ok"]

    def _resolve_confirm(self, approved: bool) -> None:
        if self._pending_confirm is not None:
            done, result = self._pending_confirm
            self._pending_confirm = None
            result["ok"] = approved
            done.set()
            self._set_view("acting")

    def _run_text_in_worker(self, text: str) -> None:
        low = text.strip().lower().rstrip(".!?")
        if low in ("/twilight", "twilight mode", "dark mode"):
            self._post("theme", "twilight")
            return
        if low in ("/daylight", "daylight mode", "light mode"):
            self._post("theme", "daylight")
            return

        m = _SWITCH_RE.match(low)
        if m:
            self._post("switch", (m.group(1).lower(), m.group(2) if m.group(2) else None))
            return

        with self.busy_lock:
            self.stop_signal.reset()
            self._post("view", "acting")
            instant = match_instant_command(text)
            if instant is not None:
                self._post("status_text", "Instant action")
                for act in instant:
                    _, status = execute_action(
                        act,
                        None,
                        dry_run=self.config.dry_run,
                        confirm_risky=self.config.confirm_risky,
                        speak_replies=self.config.speak_replies,
                        stop_signal=self.stop_signal,
                        confirm_fn=self._ask_confirm_from_worker,
                    )
                    self._post("log", f"> {act.raw} -> {status}")
                self._post("status_text", "Done")
                return

            self._post("status_text", f"Planning via {self.config.backend}...")
            try:
                run_agent_task(
                    text,
                    self.config,
                    stop_signal=self.stop_signal,
                    log=lambda msg: self._post("log", msg),
                    confirm_fn=self._ask_confirm_from_worker,
                )
                if not self.stop_signal.is_stopped:
                    self._post("status_text", "Done")
            except Exception as exc:
                self._post("log", f"Error: {exc}")
                self._post("status_text", "Error")

    def _drain_queue(self) -> None:
        try:
            while True:
                event, payload = self._ui_queue.get_nowait()
                if event == "log":
                    self._append_log(str(payload))
                elif event == "status_text":
                    self.act_status_lbl.configure(text=str(payload))
                elif event == "view":
                    self._set_view(str(payload))
                elif event == "theme":
                    self._toggle_theme(str(payload))
                elif event == "ptt_start":
                    self._on_ptt_start()
                elif event == "ptt_stop":
                    self._on_ptt_stop()
                elif event == "emergency_stop":
                    self._on_emergency_stop()
                elif event == "switch":
                    backend, model = payload  # type: ignore[misc]
                    self._switch_backend(backend, model)
                elif event == "confirm":
                    reason, raw_cmd, done, result = payload  # type: ignore[misc]
                    self._pending_confirm = (done, result)
                    self.safety_detail.configure(text=f"{reason}\nAction: {raw_cmd}")
                    self._set_view("safety")
        except queue.Empty:
            pass
        self.root.after(40, self._drain_queue)

    def _quit(self) -> None:
        self._wave_running = False
        self.stop_signal.trigger()
        self._resolve_confirm(False)
        self.hotkeys.stop()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def launch_ui(config: Config, *, theme: str = "daylight", force_setup: bool = False, skip_setup: bool = False) -> int:
    if not skip_setup:
        from .onboarding import run_onboarding_if_needed

        if not run_onboarding_if_needed(config, theme=theme, force=force_setup):
            return 0
    app = BungeeOverlayApp(config, theme=theme)
    app.run()
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="bungee-ui", description="Launch the BUNGEE Refract floating Windows dock.")
    p.add_argument("--backend", choices=["claude", "gemini", "codex"], default="gemini")
    p.add_argument("--model", default="")
    p.add_argument("--theme", choices=["daylight", "twilight"], default="daylight")
    p.add_argument("--whisper-model", default="base.en")
    p.add_argument("--language", default="en")
    p.add_argument("--hotkey", choices=["ctrl+space", "right_alt"], default="ctrl+space")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--speak", action="store_true")
    p.add_argument("--setup", action="store_true", help="Open the first-run setup walkthrough")
    p.add_argument("--skip-setup", action="store_true", help="Skip the first-run setup walkthrough")
    args = p.parse_args(argv)

    cfg = Config(
        backend=args.backend,
        model=args.model or None,
        whisper_model=args.whisper_model,
        language=None if args.language == "auto" else args.language,
        hotkey=args.hotkey,
        dry_run=args.dry_run,
        speak_replies=args.speak,
    )
    return launch_ui(cfg, theme=args.theme, force_setup=args.setup, skip_setup=args.skip_setup)


if __name__ == "__main__":
    raise SystemExit(main())
