from __future__ import annotations

import argparse
from pathlib import Path
import queue
import re
import shutil
import threading
import time
import tkinter as tk
from tkinter import messagebox

from PIL import Image, ImageTk

from .capture import enable_dpi_awareness
from .config import Config
from .executor import execute_action, speak_windows
from .instant import match_instant_command
from .planner import run_agent_task
from .safety import StopSignal
from .voice import HotkeyController, LocalTranscriber, PushToTalkRecorder

_BG = "#0B0F17"
_CARD = "#131A26"
_CARD_ALT = "#1A2333"
_BORDER = "#243047"
_TEXT = "#F1F5F9"
_MUTED = "#94A3B8"
_CYAN = "#00E5FF"
_CORAL = "#FF5A36"
_GREEN = "#22C55E"
_AMBER = "#F59E0B"

_RICH_TAG_RE = re.compile(r"\[/?[a-zA-Z0-9_ =#-]+\]")
_SWITCH_RE = re.compile(
    r"^(?:/|switch(?:\s+backend)?\s+to\s+|use\s+)(claude|gemini|codex)(?:\s+([a-z0-9._-]+))?\.?$",
    re.I,
)


def _strip_rich(msg: str) -> str:
    return _RICH_TAG_RE.sub("", msg)


def _find_logo_path() -> Path | None:
    here = Path(__file__).resolve()
    for base in (here.parents[2], Path.cwd()):
        for name in ("bungee-logo.png", "bungee-logo.jpg"):
            p = base / "assets" / name
            if p.exists():
                return p
    return None


class BungeeOverlayApp:
    """Floating always-on-top Windows overlay HUD for BUNGEE."""

    def __init__(self, config: Config) -> None:
        enable_dpi_awareness()
        self.config = config
        self.stop_signal = StopSignal()
        self.recorder = PushToTalkRecorder()
        self.transcriber = LocalTranscriber(model_size=config.whisper_model, language=config.language)
        self.busy_lock = threading.Lock()
        self._ui_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self._collapsed = False
        self._drag_x = 0
        self._drag_y = 0
        self._logo_img: ImageTk.PhotoImage | None = None

        self.root = tk.Tk()
        self.root.title("BUNGEE")
        self.root.configure(bg=_BORDER)
        self.root.attributes("-topmost", True)
        self.root.overrideredirect(True)

        self._build_ui()
        self._position_bottom_right()
        self._refresh_toggles()

        self.hotkeys = HotkeyController(
            self.config.hotkey,
            on_ptt_start=lambda: self._post("ptt_start", None),
            on_ptt_stop=lambda: self._post("ptt_stop", None),
            on_emergency_stop=lambda: self._post("emergency_stop", None),
        )
        self.hotkeys.start()

        # Preload local Whisper in the background so first push-to-talk is snappy
        self._set_status("Loading Whisper...", _AMBER)
        threading.Thread(target=self._preload_whisper, daemon=True).start()

        self.root.after(40, self._drain_queue)

    def _post(self, event: str, payload: object) -> None:
        self._ui_queue.put((event, payload))

    def _preload_whisper(self) -> None:
        try:
            self.transcriber.load()
            self._post("log", f"Local Whisper ({self.config.whisper_model}) ready.")
            self._post("status", ("Ready", _GREEN))
        except Exception as exc:
            self._post("log", f"Whisper load error: {exc}")
            self._post("status", ("STT Error", _CORAL))

    def _position_bottom_right(self) -> None:
        self.root.update_idletasks()
        w = self.root.winfo_reqwidth()
        h = self.root.winfo_reqheight()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(20, sw - w - 24)
        y = max(20, sh - h - 72)
        self.root.geometry(f"+{x}+{y}")

    def _start_drag(self, event: tk.Event) -> None:
        self._drag_x = event.x
        self._drag_y = event.y

    def _on_drag(self, event: tk.Event) -> None:
        x = self.root.winfo_x() + (event.x - self._drag_x)
        y = self.root.winfo_y() + (event.y - self._drag_y)
        self.root.geometry(f"+{x}+{y}")

    def _build_ui(self) -> None:
        outer = tk.Frame(self.root, bg=_BG, padx=14, pady=12)
        outer.pack(fill="both", expand=True, padx=1, pady=1)

        # Header (draggable)
        header = tk.Frame(outer, bg=_BG, cursor="fleur")
        header.pack(fill="x")
        header.bind("<ButtonPress-1>", self._start_drag)
        header.bind("<B1-Motion>", self._on_drag)

        logo_path = _find_logo_path()
        if logo_path is not None:
            try:
                img = Image.open(logo_path).resize((24, 24), Image.Resampling.LANCZOS)
                self._logo_img = ImageTk.PhotoImage(img)
                logo_lbl = tk.Label(header, image=self._logo_img, bg=_BG)
                logo_lbl.pack(side="left", padx=(0, 8))
                logo_lbl.bind("<ButtonPress-1>", self._start_drag)
                logo_lbl.bind("<B1-Motion>", self._on_drag)
            except Exception:
                pass

        title = tk.Label(header, text="BUNGEE", fg=_TEXT, bg=_BG, font=("Segoe UI", 12, "bold"))
        title.pack(side="left")
        title.bind("<ButtonPress-1>", self._start_drag)
        title.bind("<B1-Motion>", self._on_drag)

        self.status_lbl = tk.Label(
            header,
            text="● Ready",
            fg=_GREEN,
            bg=_CARD,
            font=("Segoe UI", 9, "bold"),
            padx=8,
            pady=2,
        )
        self.status_lbl.pack(side="left", padx=(10, 0))

        close_btn = tk.Button(
            header,
            text="×",
            command=self._quit,
            fg=_MUTED,
            bg=_BG,
            activebackground=_CARD_ALT,
            activeforeground=_TEXT,
            bd=0,
            font=("Segoe UI", 12, "bold"),
            cursor="hand2",
            padx=6,
        )
        close_btn.pack(side="right")

        self.collapse_btn = tk.Button(
            header,
            text="−",
            command=self._toggle_collapse,
            fg=_MUTED,
            bg=_BG,
            activebackground=_CARD_ALT,
            activeforeground=_TEXT,
            bd=0,
            font=("Segoe UI", 12, "bold"),
            cursor="hand2",
            padx=6,
        )
        self.collapse_btn.pack(side="right")

        # Body container (collapsible)
        self.body = tk.Frame(outer, bg=_BG)
        self.body.pack(fill="both", expand=True, pady=(10, 0))

        # Row 1: Backend switcher + Mode toggles
        row1 = tk.Frame(self.body, bg=_BG)
        row1.pack(fill="x", pady=(0, 8))

        seg = tk.Frame(row1, bg=_CARD, padx=3, pady=3)
        seg.pack(side="left")

        self.gemini_btn = tk.Button(
            seg,
            text="Gemini",
            command=lambda: self._switch_backend("gemini"),
            bd=0,
            font=("Segoe UI", 9, "bold"),
            padx=12,
            pady=4,
            cursor="hand2",
        )
        self.gemini_btn.pack(side="left")

        self.claude_btn = tk.Button(
            seg,
            text="Claude",
            command=lambda: self._switch_backend("claude"),
            bd=0,
            font=("Segoe UI", 9, "bold"),
            padx=12,
            pady=4,
            cursor="hand2",
        )
        self.claude_btn.pack(side="left", padx=(3, 0))

        self.mode_btn = tk.Button(
            row1,
            text="LIVE",
            command=self._toggle_dry_run,
            bd=0,
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=5,
            cursor="hand2",
        )
        self.mode_btn.pack(side="right")

        self.speak_btn = tk.Button(
            row1,
            text="Voice Off",
            command=self._toggle_speak,
            bd=0,
            font=("Segoe UI", 9),
            padx=8,
            pady=5,
            cursor="hand2",
        )
        self.speak_btn.pack(side="right", padx=(0, 6))

        # Row 2: Push-to-Talk + Emergency Stop
        row2 = tk.Frame(self.body, bg=_BG)
        row2.pack(fill="x", pady=(0, 8))

        hotkey_label = self.config.hotkey.upper()
        self.ptt_btn = tk.Button(
            row2,
            text=f"Hold to Talk  ({hotkey_label})",
            fg=_BG,
            bg=_CYAN,
            activebackground="#4DF0FF",
            activeforeground=_BG,
            bd=0,
            font=("Segoe UI", 10, "bold"),
            padx=14,
            pady=8,
            cursor="hand2",
        )
        self.ptt_btn.pack(side="left", fill="x", expand=True)
        self.ptt_btn.bind("<ButtonPress-1>", lambda _e: self._on_ptt_start())
        self.ptt_btn.bind("<ButtonRelease-1>", lambda _e: self._on_ptt_stop())

        self.stop_btn = tk.Button(
            row2,
            text="Stop",
            command=self._on_emergency_stop,
            fg=_TEXT,
            bg=_CORAL,
            activebackground="#FF785A",
            activeforeground=_TEXT,
            bd=0,
            font=("Segoe UI", 10, "bold"),
            padx=14,
            pady=8,
            cursor="hand2",
        )
        self.stop_btn.pack(side="right", padx=(8, 0))

        # Row 3: Text input
        row3 = tk.Frame(self.body, bg=_CARD, padx=6, pady=4)
        row3.pack(fill="x", pady=(0, 8))

        self.entry = tk.Entry(
            row3,
            bg=_CARD,
            fg=_TEXT,
            insertbackground=_CYAN,
            bd=0,
            font=("Segoe UI", 9),
            width=36,
        )
        self.entry.pack(side="left", fill="x", expand=True, padx=(2, 6))
        self.entry.bind("<Return>", self._on_submit_text)

        send_btn = tk.Button(
            row3,
            text="Run",
            command=self._on_submit_text,
            fg=_CYAN,
            bg=_CARD_ALT,
            activebackground=_BORDER,
            activeforeground=_TEXT,
            bd=0,
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=3,
            cursor="hand2",
        )
        send_btn.pack(side="right")

        # Row 4: Activity feed
        self.log_box = tk.Text(
            self.body,
            height=7,
            width=44,
            bg=_CARD,
            fg=_MUTED,
            bd=0,
            font=("Consolas", 8),
            wrap="word",
            state="disabled",
            padx=8,
            pady=6,
        )
        self.log_box.pack(fill="both", expand=True)

        self._append_log(f"BUNGEE ready ({self.config.backend}). Hold {hotkey_label} or type below.")

    def _toggle_collapse(self) -> None:
        self._collapsed = not self._collapsed
        if self._collapsed:
            self.body.pack_forget()
            self.collapse_btn.configure(text="+")
        else:
            self.body.pack(fill="both", expand=True, pady=(10, 0))
            self.collapse_btn.configure(text="−")

    def _refresh_toggles(self) -> None:
        is_gem = self.config.backend == "gemini"
        self.gemini_btn.configure(
            bg=_CYAN if is_gem else _CARD,
            fg=_BG if is_gem else _MUTED,
        )
        self.claude_btn.configure(
            bg=_CORAL if not is_gem else _CARD,
            fg=_TEXT if not is_gem else _MUTED,
        )

        if self.config.dry_run:
            self.mode_btn.configure(text="DRY-RUN", bg=_AMBER, fg=_BG)
        else:
            self.mode_btn.configure(text="LIVE", bg=_GREEN, fg=_BG)

        self.speak_btn.configure(
            text="Voice On" if self.config.speak_replies else "Voice Off",
            bg=_CARD_ALT if self.config.speak_replies else _CARD,
            fg=_CYAN if self.config.speak_replies else _MUTED,
        )

    def _switch_backend(self, name: str, model: str | None = None) -> None:
        bin_path = shutil.which(f"{name}.cmd") or shutil.which(name)
        if not bin_path:
            self._append_log(f"CLI `{name}` not found on PATH.")
            return
        self.config.switch_backend(name, model=model)
        self._refresh_toggles()
        self._append_log(f"Switched backend -> {self.config.backend} ({self.config.active_model() or 'default'})")
        if self.config.speak_replies:
            speak_windows(f"Switched to {self.config.backend}")

    def _toggle_dry_run(self) -> None:
        self.config.dry_run = not self.config.dry_run
        self._refresh_toggles()
        self._append_log("Mode -> DRY-RUN" if self.config.dry_run else "Mode -> LIVE")

    def _toggle_speak(self) -> None:
        self.config.speak_replies = not self.config.speak_replies
        self._refresh_toggles()

    def _set_status(self, text: str, color: str) -> None:
        self.status_lbl.configure(text=f"● {text}", fg=color)

    def _append_log(self, text: str) -> None:
        clean = _strip_rich(text)
        ts = time.strftime("%H:%M:%S")
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"[{ts}] {clean}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _on_ptt_start(self) -> None:
        if self.recorder.start():
            self._set_status("Listening...", _CORAL)
            self.ptt_btn.configure(bg=_CORAL, fg=_TEXT, text="Listening... (release to send)")

    def _on_ptt_stop(self) -> None:
        audio = self.recorder.stop()
        hotkey_label = self.config.hotkey.upper()
        self.ptt_btn.configure(bg=_CYAN, fg=_BG, text=f"Hold to Talk  ({hotkey_label})")
        if audio.size == 0:
            self._set_status("Ready", _GREEN)
            return

        self._set_status("Transcribing...", _AMBER)

        def _worker() -> None:
            t0 = time.perf_counter()
            transcript = self.transcriber.transcribe(audio)
            ms = int((time.perf_counter() - t0) * 1000)
            if not transcript:
                self._post("log", "(no speech detected)")
                self._post("status", ("Ready", _GREEN))
                return
            self._post("log", f"Heard ({ms} ms): {transcript}")
            self._run_text_in_worker(transcript)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_emergency_stop(self) -> None:
        self.stop_signal.trigger()
        self._set_status("Stopped", _CORAL)
        self._append_log("Emergency stop triggered (Esc x2).")

    def _on_submit_text(self, _event=None) -> None:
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

    def _run_text_in_worker(self, text: str) -> None:
        low = text.strip().lower().rstrip(".!?")
        m = _SWITCH_RE.match(low)
        if m:
            self._post("switch", (m.group(1).lower(), m.group(2) if m.group(2) else None))
            self._post("status", ("Ready", _GREEN))
            return

        with self.busy_lock:
            self.stop_signal.reset()
            instant = match_instant_command(text)
            if instant is not None:
                self._post("status", ("Acting...", _CYAN))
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
                self._post("status", ("Ready", _GREEN))
                return

            self._post("status", (f"Planning ({self.config.backend})...", _CYAN))
            try:
                run_agent_task(
                    text,
                    self.config,
                    stop_signal=self.stop_signal,
                    log=lambda msg: self._post("log", msg),
                    confirm_fn=self._ask_confirm_from_worker,
                )
            except Exception as exc:
                self._post("log", f"Error: {exc}")
            finally:
                if not self.stop_signal.is_stopped:
                    self._post("status", ("Ready", _GREEN))

    def _drain_queue(self) -> None:
        try:
            while True:
                event, payload = self._ui_queue.get_nowait()
                if event == "log":
                    self._append_log(str(payload))
                elif event == "status":
                    text, color = payload  # type: ignore[misc]
                    self._set_status(text, color)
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
                    result["ok"] = messagebox.askyesno(
                        "BUNGEE Safety Check",
                        f"{reason}\n\nAction: {raw_cmd}\n\nAllow this action?",
                        parent=self.root,
                    )
                    done.set()
        except queue.Empty:
            pass
        self.root.after(40, self._drain_queue)

    def _quit(self) -> None:
        self.stop_signal.trigger()
        self.hotkeys.stop()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def launch_ui(config: Config) -> int:
    app = BungeeOverlayApp(config)
    app.run()
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="bungee-ui", description="Launch the BUNGEE floating Windows overlay UI.")
    p.add_argument("--backend", choices=["claude", "gemini", "codex"], default="gemini")
    p.add_argument("--model", default="")
    p.add_argument("--whisper-model", default="base.en")
    p.add_argument("--language", default="en")
    p.add_argument("--hotkey", choices=["ctrl+space", "right_alt"], default="ctrl+space")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--speak", action="store_true")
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
    return launch_ui(cfg)


if __name__ == "__main__":
    raise SystemExit(main())
