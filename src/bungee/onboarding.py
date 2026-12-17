from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tkinter as tk

import sounddevice as sd

from .capture import capture_screen, enable_dpi_awareness
from .config import Config
from .ui import THEMES, _apply_win11_rounded_corners, _find_asset, _make_rounded_logo


def _state_file() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".bungee")
    return base / "Bungee" / "state.json"


def load_saved_state() -> dict:
    p = _state_file()
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(data: dict) -> None:
    p = _state_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    existing = load_saved_state()
    existing.update(data)
    p.write_text(json.dumps(existing, indent=2), encoding="utf-8")


def needs_onboarding() -> bool:
    return not bool(load_saved_state().get("onboarding_done", False))


class BungeeOnboardingWizard:
    """3-step Refract-styled first-run setup wizard for BUNGEE."""

    def __init__(self, config: Config, *, theme: str = "daylight") -> None:
        enable_dpi_awareness()
        self.config = config
        self.theme_name = theme if theme in THEMES else "daylight"
        self.step = 0
        self.completed = False

        self.root = tk.Tk()
        self.start_dry_run = tk.BooleanVar(master=self.root, value=True)
        self.root.title("bungee — Setup")
        self.root.attributes("-topmost", True)
        self.root.resizable(False, False)

        ico_path = _find_asset("bungee-logo.ico")
        if ico_path is not None:
            try:
                self.root.iconbitmap(str(ico_path))
            except Exception:
                pass

        self._logo_img = _make_rounded_logo(32)
        self._build_ui()
        self._render_step()
        self._center_window()
        _apply_win11_rounded_corners(self.root)

    @property
    def t(self) -> dict[str, str]:
        return THEMES[self.theme_name]

    def _center_window(self) -> None:
        self.root.update_idletasks()
        w, h = 540, 430
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(20, (sw - w) // 2)
        y = max(20, (sh - h) // 2)
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _build_ui(self) -> None:
        t = self.t
        self.root.configure(bg=t["surface"])

        # Top header
        hdr = tk.Frame(self.root, bg=t["surface"], padx=24, pady=18)
        hdr.pack(fill="x")

        if self._logo_img is not None:
            tk.Label(hdr, image=self._logo_img, bg=t["surface"]).pack(side="left", padx=(0, 10))

        title_col = tk.Frame(hdr, bg=t["surface"])
        title_col.pack(side="left")
        tk.Label(
            title_col, text="bungee", bg=t["surface"], fg=t["ink"], font=("Segoe UI", 14, "bold")
        ).pack(anchor="w")
        tk.Label(
            title_col,
            text="First-time setup · no API keys required",
            bg=t["surface"],
            fg=t["muted"],
            font=("Segoe UI", 9),
        ).pack(anchor="w")

        self.step_badge = tk.Label(
            hdr,
            text="Step 1 of 3",
            bg=t["well"],
            fg=t["muted"],
            font=("Consolas", 9),
            padx=10,
            pady=4,
        )
        self.step_badge.pack(side="right")

        tk.Frame(self.root, height=1, bg=t["divider"]).pack(fill="x")

        # Main step body
        self.body = tk.Frame(self.root, bg=t["surface"], padx=24, pady=18)
        self.body.pack(fill="both", expand=True)

        tk.Frame(self.root, height=1, bg=t["divider"]).pack(fill="x")

        # Footer buttons
        ftr = tk.Frame(self.root, bg=t["surface"], padx=24, pady=14)
        ftr.pack(fill="x")

        self.back_btn = tk.Button(
            ftr,
            text="Back",
            command=self._prev_step,
            bg=t["well"],
            fg=t["muted"],
            bd=0,
            font=("Segoe UI", 9, "bold"),
            padx=14,
            pady=6,
            cursor="hand2",
        )
        self.back_btn.pack(side="left")

        self.next_btn = tk.Button(
            ftr,
            text="Continue",
            command=self._next_step,
            bg=t["allow_bg"],
            fg=t["allow_fg"],
            bd=0,
            font=("Segoe UI", 9, "bold"),
            padx=18,
            pady=6,
            cursor="hand2",
        )
        self.next_btn.pack(side="right")

    def _clear_body(self) -> None:
        for w in self.body.winfo_children():
            w.destroy()

    def _check_hardware(self) -> tuple[str, str]:
        try:
            mic = sd.query_devices(kind="input")["name"]
            mic_txt = f"OK — {mic[:44]}"
        except Exception:
            mic_txt = "No microphone detected"

        try:
            s = capture_screen(max_width=640, include_uia=False)
            scr_txt = f"OK — {s.screen_width}x{s.screen_height} primary display"
        except Exception:
            scr_txt = "Screen capture unavailable"
        return mic_txt, scr_txt

    def _launch_login_shell(self, command: str) -> None:
        if os.name == "nt":
            subprocess.Popen(
                ["powershell", "-NoExit", "-Command", command],
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
            )

    def _render_step(self) -> None:
        self._clear_body()
        t = self.t
        self.step_badge.configure(text=f"Step {self.step + 1} of 3")

        if self.step == 0:
            self.back_btn.configure(state="disabled")
            self.next_btn.configure(text="Continue")

            tk.Label(
                self.body,
                text="Welcome to Bungee",
                bg=t["surface"],
                fg=t["ink"],
                font=("Segoe UI", 13, "bold"),
            ).pack(anchor="w")
            tk.Label(
                self.body,
                text="Talk to your Windows desktop using local offline Whisper and your Gemini or Claude subscription.",
                bg=t["surface"],
                fg=t["muted"],
                font=("Segoe UI", 9),
                wraplength=480,
                justify="left",
            ).pack(anchor="w", pady=(4, 14))

            mic_txt, scr_txt = self._check_hardware()
            for label, val in [
                ("Microphone", mic_txt),
                ("Screen capture", scr_txt),
                ("Local voice engine", f"faster-whisper ({self.config.whisper_model}, offline on CPU)"),
            ]:
                row = tk.Frame(self.body, bg=t["well"], padx=12, pady=9)
                row.pack(fill="x", pady=4)
                tk.Label(row, text=label, bg=t["well"], fg=t["ink"], font=("Segoe UI", 9, "bold")).pack(side="left")
                tk.Label(row, text=val, bg=t["well"], fg=t["muted"], font=("Consolas", 8)).pack(side="right")

            tk.Button(
                self.body,
                text="Re-check devices",
                command=self._render_step,
                bg=t["surface"],
                fg=t["gem_accent"],
                bd=0,
                font=("Segoe UI", 9, "bold"),
                cursor="hand2",
            ).pack(anchor="e", pady=(8, 0))

        elif self.step == 1:
            self.back_btn.configure(state="normal")
            self.next_btn.configure(text="Continue")

            tk.Label(
                self.body,
                text="Connect Gemini or Claude",
                bg=t["surface"],
                fg=t["ink"],
                font=("Segoe UI", 13, "bold"),
            ).pack(anchor="w")
            tk.Label(
                self.body,
                text="Bungee uses your signed-in subscription CLI — no API keys needed. Sign in to either (or both) and switch anytime.",
                bg=t["surface"],
                fg=t["muted"],
                font=("Segoe UI", 9),
                wraplength=480,
                justify="left",
            ).pack(anchor="w", pady=(4, 12))

            gem_ok = bool(shutil.which("gemini.cmd") or shutil.which("gemini"))
            cla_ok = bool(shutil.which("claude.cmd") or shutil.which("claude"))

            for key, title, ok, login_cmd, bg_pill, fg_pill in [
                ("gemini", "Gemini CLI (Google login)", gem_ok, "gemini", t["gem_bg"], t["gem_ink"]),
                ("claude", "Claude Code (Anthropic login)", cla_ok, "claude auth login", t["cla_bg"], t["cla_ink"]),
            ]:
                card = tk.Frame(self.body, bg=t["well"], padx=12, pady=10)
                card.pack(fill="x", pady=5)
                left = tk.Frame(card, bg=t["well"])
                left.pack(side="left")
                tk.Label(left, text=title, bg=t["well"], fg=t["ink"], font=("Segoe UI", 9, "bold")).pack(anchor="w")
                status = "Installed on PATH" if ok else "Not installed yet"
                tk.Label(left, text=status, bg=t["well"], fg=t["muted"], font=("Consolas", 8)).pack(anchor="w")

                btns = tk.Frame(card, bg=t["well"])
                btns.pack(side="right")

                is_default = self.config.backend == key
                tk.Button(
                    btns,
                    text="Default" if is_default else "Set default",
                    command=lambda k=key: self._set_default_backend(k),
                    bg=bg_pill if is_default else t["surface"],
                    fg=fg_pill if is_default else t["muted"],
                    bd=0,
                    font=("Segoe UI", 8, "bold"),
                    padx=9,
                    pady=4,
                    cursor="hand2",
                ).pack(side="left", padx=(0, 6))

                if ok:
                    tk.Button(
                        btns,
                        text="Sign in",
                        command=lambda c=login_cmd: self._launch_login_shell(c),
                        bg=t["allow_bg"],
                        fg=t["allow_fg"],
                        bd=0,
                        font=("Segoe UI", 8, "bold"),
                        padx=10,
                        pady=4,
                        cursor="hand2",
                    ).pack(side="left")

            tk.Button(
                self.body,
                text="Refresh CLI status",
                command=self._render_step,
                bg=t["surface"],
                fg=t["gem_accent"],
                bd=0,
                font=("Segoe UI", 9, "bold"),
                cursor="hand2",
            ).pack(anchor="e", pady=(6, 0))

        else:
            self.back_btn.configure(state="normal")
            self.next_btn.configure(text="Launch Bungee")

            tk.Label(
                self.body,
                text="You're ready to fly",
                bg=t["surface"],
                fg=t["ink"],
                font=("Segoe UI", 13, "bold"),
            ).pack(anchor="w")
            tk.Label(
                self.body,
                text="Keep these four controls handy. You can re-open this guide anytime with `bungee-ui --setup`.",
                bg=t["surface"],
                fg=t["muted"],
                font=("Segoe UI", 9),
                wraplength=480,
                justify="left",
            ).pack(anchor="w", pady=(4, 12))

            tips = [
                ("Hold Ctrl+Space", "Speak a command, then release to run"),
                ("Press Esc twice", "Instant emergency stop at any time"),
                ('"Switch to Gemini / Claude"', "Switch subscriptions live by voice or click"),
                ("Safety Gate", "Asks before sending, deleting, paying, or password fields"),
            ]
            for k, desc in tips:
                row = tk.Frame(self.body, bg=t["well"], padx=12, pady=7)
                row.pack(fill="x", pady=3)
                tk.Label(row, text=k, bg=t["well"], fg=t["ink"], font=("Consolas", 8, "bold")).pack(side="left")
                tk.Label(row, text=desc, bg=t["well"], fg=t["muted"], font=("Segoe UI", 8)).pack(side="right")

            tk.Checkbutton(
                self.body,
                text="Start in safe Dry-run mode for my first test (plans without clicking)",
                variable=self.start_dry_run,
                bg=t["surface"],
                fg=t["ink"],
                activebackground=t["surface"],
                selectcolor=t["well"],
                font=("Segoe UI", 9),
            ).pack(anchor="w", pady=(10, 0))

    def _set_default_backend(self, backend: str) -> None:
        self.config.switch_backend(backend)
        self._render_step()

    def _prev_step(self) -> None:
        if self.step > 0:
            self.step -= 1
            self._render_step()

    def _next_step(self) -> None:
        if self.step < 2:
            self.step += 1
            self._render_step()
            return
        self.config.dry_run = bool(self.start_dry_run.get())
        save_state({"onboarding_done": True, "backend": self.config.backend, "theme": self.theme_name})
        self.completed = True
        self.root.destroy()

    def run(self) -> bool:
        self.root.mainloop()
        return self.completed


def run_onboarding_if_needed(config: Config, *, theme: str = "daylight", force: bool = False) -> bool:
    """Run first-time setup wizard when needed. Returns False if user closed the wizard early."""
    if not force and not needs_onboarding():
        saved = load_saved_state()
        if saved.get("backend") in ("gemini", "claude", "codex"):
            config.switch_backend(saved["backend"])
        return True
    wizard = BungeeOnboardingWizard(config, theme=theme)
    return wizard.run()
