from __future__ import annotations

import argparse
import ctypes
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser

import sounddevice as sd
import webview

from .capture import capture_screen, enable_dpi_awareness
from .config import Config
from .executor import execute_action, speak_windows
from .instant import match_instant_command
from .planner import (
    list_available_models,
    list_ollama_models,
    resolve_anthropic_api_key,
    resolve_gemini_api_key,
    resolve_ollama_url,
    resolve_openai_api_key,
    run_agent_task,
)
from .safety import StopSignal
from .voice import HotkeyController, LocalTranscriber, PushToTalkRecorder

_RICH_TAG_RE = re.compile(r"\[/?[a-zA-Z0-9_ =#-]+\]")
_SWITCH_RE = re.compile(
    r"^(?:/|switch(?:\s+backend)?\s+to\s+|use\s+)(claude|gemini|openai|codex|chatgpt|ollama)(?:\s+([a-z0-9._:-]+))?\.?$",
    re.I,
)

# Window dimensions (logical px) for each Refract UI state
_VIEW_SIZES: dict[str, tuple[int, int]] = {
    "idle": (930, 64),
    "listening": (930, 142),
    "acting": (930, 236),
    "safety": (930, 162),
    "mini": (268, 48),
    "wizard": (600, 560),
}


def _strip_rich(msg: str) -> str:
    return _RICH_TAG_RE.sub("", msg)


def _find_dock_html() -> Path:
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "bungee" / "ui_assets" / "dock.html")
        candidates.append(Path(meipass) / "ui_assets" / "dock.html")
    candidates.append(Path(__file__).resolve().parent / "ui_assets" / "dock.html")
    for p in candidates:
        if p.exists():
            return p
    raise FileNotFoundError("Could not locate bungee/ui_assets/dock.html")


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


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def _style_bungee_windows(pill: bool = False) -> None:
    """Apply WDA_EXCLUDEFROMCAPTURE + Windows 11 rounded corners / true pill region to Bungee windows."""
    if os.name != "nt":
        return
    try:
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        dwmapi = ctypes.windll.dwmapi
        WDA_EXCLUDEFROMCAPTURE = 0x00000011
        DWMWA_WINDOW_CORNER_PREFERENCE = 33
        DWMWCP_ROUND = ctypes.c_int(2)
        my_pid = os.getpid()
        EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def _cb(hwnd, _lparam):
            pid = ctypes.c_ulong(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == my_pid and user32.IsWindowVisible(hwnd):
                user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)
                try:
                    dwmapi.DwmSetWindowAttribute(
                        hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(DWMWCP_ROUND), ctypes.sizeof(DWMWCP_ROUND)
                    )
                except Exception:
                    pass
                rect = _RECT()
                if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                    rw = max(1, rect.right - rect.left)
                    rh = max(1, rect.bottom - rect.top)
                    diam = rh if pill else min(48, rh)
                    rgn = gdi32.CreateRoundRectRgn(0, 0, rw + 1, rh + 1, diam, diam)
                    if rgn:
                        user32.SetWindowRgn(hwnd, rgn, True)
            return True

        user32.EnumWindows(EnumWindowsProc(_cb), 0)
    except Exception:
        pass


def _screen_size() -> tuple[int, int]:
    if os.name == "nt":
        try:
            user32 = ctypes.windll.user32
            return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))
        except Exception:
            pass
    return 1920, 1080


class _JsBridge:
    """Thin public-method bridge for pywebview js_api (avoids exposing internal objects to CLR introspection)."""

    def __init__(self, app: "BungeeWebApp") -> None:
        self._app = app

    def on_ready(self) -> None:
        self._app.on_ready()

    def set_view(self, view: str) -> None:
        self._app.set_view(view)

    def open_setup(self) -> None:
        self._app.open_setup()

    def open_url(self, url: str) -> None:
        self._app.open_url(url)

    def launch_claude_login(self) -> None:
        self._app.launch_claude_login()

    def launch_codex_login(self) -> None:
        self._app.launch_codex_login()

    def detect_ollama(self, url: str) -> None:
        self._app.detect_ollama(url)

    def finish_wizard(self, payload: dict) -> None:
        self._app.finish_wizard(payload)

    def switch_backend(self, name: str, model: str | None = None) -> None:
        self._app.switch_backend(name, model)

    def select_model(self, model: str) -> None:
        self._app.select_model(model)

    def toggle_dry_run(self) -> None:
        self._app.toggle_dry_run()

    def toggle_theme(self, target: str | None = None) -> None:
        self._app.toggle_theme(target)

    def ptt_start(self) -> None:
        self._app.ptt_start()

    def ptt_stop(self) -> None:
        self._app.ptt_stop()

    def toggle_mic(self) -> None:
        self._app.toggle_mic()

    def cancel_mic(self) -> None:
        self._app.cancel_mic()

    def submit_text(self, text: str) -> None:
        self._app.submit_text(text)

    def emergency_stop(self) -> None:
        self._app.emergency_stop()

    def resolve_confirm(self, approved: bool) -> None:
        self._app.resolve_confirm(approved)

    def quit_app(self) -> None:
        self._app.quit_app()


class BungeeWebApp:
    """Edge WebView2 host for the pixel-faithful Refract Bungee dock & setup wizard."""

    def __init__(self, config: Config, *, theme: str = "daylight", force_setup: bool = False, skip_setup: bool = False) -> None:
        enable_dpi_awareness()
        self.config = config
        self.theme_name = theme if theme in ("daylight", "twilight") else "daylight"
        self.stop_signal = StopSignal()
        self._gen_lock = threading.Lock()
        self._task_gen = 0
        self._active_stop: StopSignal | None = None
        self.session_history: list[str] = []
        self.recorder = PushToTalkRecorder()
        self.transcriber = LocalTranscriber(model_size=config.whisper_model, language=config.language)
        self.busy_lock = threading.Lock()
        self._pending_confirm: tuple[threading.Event, dict[str, bool]] | None = None
        self.window: webview.Window | None = None

        saved = load_saved_state()
        if saved.get("gemini_api_key") and not self.config.gemini_api_key:
            self.config.gemini_api_key = str(saved["gemini_api_key"]).strip()
        if saved.get("anthropic_api_key") and not self.config.anthropic_api_key:
            self.config.anthropic_api_key = str(saved["anthropic_api_key"]).strip()
        if saved.get("openai_api_key") and not self.config.openai_api_key:
            self.config.openai_api_key = str(saved["openai_api_key"]).strip()
        if saved.get("ollama_url"):
            self.config.ollama_url = str(saved["ollama_url"]).strip()
        if saved.get("gemini_auth") in ("api_key", "cli"):
            self.config.gemini_auth = saved["gemini_auth"]
        if saved.get("claude_auth") in ("subscription", "api_key"):
            self.config.claude_auth = saved["claude_auth"]
        if saved.get("openai_auth") in ("subscription", "api_key"):
            self.config.openai_auth = saved["openai_auth"]
        if saved.get("gemini_model"):
            self.config.gemini_model = str(saved["gemini_model"]).strip()
        if saved.get("claude_model"):
            self.config.claude_model = str(saved["claude_model"]).strip()
        if saved.get("openai_model"):
            self.config.openai_model = str(saved["openai_model"]).strip()
        if saved.get("ollama_model"):
            self.config.ollama_model = str(saved["ollama_model"]).strip()
        if saved.get("backend") in ("gemini", "claude", "openai", "codex", "ollama") and not force_setup:
            self.config.switch_backend(saved["backend"])
        if saved.get("theme") in ("daylight", "twilight"):
            self.theme_name = saved["theme"]
        self._models_cache: dict[str, list[str]] = {}

        show_wizard = (force_setup or needs_onboarding()) and not skip_setup
        self.view_state = "wizard" if show_wizard else "idle"
        self._stay_mini = False

        self.hotkeys = HotkeyController(
            self.config.hotkey,
            on_ptt_start=self.ptt_start,
            on_ptt_stop=self.ptt_stop,
            on_emergency_stop=self.emergency_stop,
        )

    def _eval_js(self, js: str) -> None:
        if self.window is not None:
            try:
                self.window.evaluate_js(js)
            except Exception:
                pass

    def _push_state(self, **extra: object) -> None:
        models = self._models_cache.get(self.config.backend)
        if not models:
            models = list_available_models(self.config.backend, self.config)
            self._models_cache[self.config.backend] = models
        payload: dict[str, object] = {
            "view": self.view_state,
            "backend": self.config.backend,
            "model": self.config.active_model() or (models[0] if models else ""),
            "models": models,
            "dryRun": self.config.dry_run,
            "theme": self.theme_name,
        }
        payload.update(extra)
        self._eval_js(f"applyStateFromPython({json.dumps(payload)})")

    def _push_log(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        line = f"[{ts}] {_strip_rich(msg)}"
        self._eval_js(f"appendLogFromPython({json.dumps(line)})")

    def _resize_for_view(self, view: str) -> None:
        if self.window is None:
            return
        w, h = _VIEW_SIZES.get(view, (720, 64))
        sw, sh = _screen_size()
        try:
            self.window.resize(w, h)
            if view == "wizard":
                self.window.move(max(20, (sw - w) // 2), max(20, (sh - h) // 2))
            elif view == "mini":
                self.window.move(max(20, sw - w - 28), max(20, sh - h - 76))
            else:
                self.window.move(max(20, (sw - w) // 2), max(20, sh - h - 76))
        except Exception:
            pass

    # ---- JS API methods ----
    def on_ready(self) -> None:
        self._resize_for_view(self.view_state)
        _style_bungee_windows(pill=self.view_state in ("idle", "mini"))
        self._push_state(
            geminiKey=resolve_gemini_api_key(self.config) or "",
            anthropicKey=resolve_anthropic_api_key(self.config) or "",
            openaiKey=resolve_openai_api_key(self.config) or "",
            ollamaUrl=resolve_ollama_url(self.config),
            geminiAuth=self.config.gemini_auth,
            claudeAuth=self.config.claude_auth,
            openaiAuth=self.config.openai_auth,
        )
        if self.view_state == "wizard":
            threading.Thread(target=self._probe_hardware_for_wizard, daemon=True).start()
        threading.Thread(target=self._preload_whisper, daemon=True).start()

    def _probe_hardware_for_wizard(self) -> None:
        try:
            mic = f"OK — {sd.query_devices(kind='input')['name'][:38]}"
        except Exception:
            mic = "No microphone found"
        try:
            s = capture_screen(max_width=640, include_uia=False)
            scr = f"OK — {s.screen_width}x{s.screen_height} display"
        except Exception:
            scr = "Screen capture unavailable"
        cla = "Claude CLI installed" if (shutil.which("claude.cmd") or shutil.which("claude")) else "CLI not installed (use API key)"
        cod = "Codex CLI installed" if (shutil.which("codex.cmd") or shutil.which("codex")) else "CLI not installed (npm i -g @openai/codex)"
        ollama_models = list_ollama_models(self.config)
        oll = f"{len(ollama_models)} model(s): {', '.join(ollama_models[:3])}" if ollama_models else "Not reachable (start Ollama)"
        self._push_state(hwMic=mic, hwScreen=scr, claudeStatus=cla, codexStatus=cod, ollamaStatus=oll)

    def _preload_whisper(self) -> None:
        try:
            self.transcriber.load()
            self._push_log(f"Local Whisper ({self.config.whisper_model}) ready.")
        except Exception as exc:
            self._push_log(f"Whisper error: {exc}")

    def set_view(self, view: str) -> None:
        if view == "mini":
            self._stay_mini = True
        elif view in ("idle", "wizard"):
            self._stay_mini = False
        self.view_state = view
        self._resize_for_view(view)
        _style_bungee_windows(pill=view in ("idle", "mini"))
        self._push_state()

    def open_setup(self) -> None:
        self.set_view("wizard")
        threading.Thread(target=self._probe_hardware_for_wizard, daemon=True).start()

    def open_url(self, url: str) -> None:
        webbrowser.open(url)

    def launch_claude_login(self) -> None:
        if os.name == "nt":
            subprocess.Popen(
                ["powershell", "-NoExit", "-Command", "claude auth login"],
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
            )

    def launch_codex_login(self) -> None:
        if os.name == "nt":
            subprocess.Popen(
                ["powershell", "-NoExit", "-Command", "codex login"],
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
            )

    def detect_ollama(self, url: str) -> None:
        clean = (url or "http://127.0.0.1:11434").strip()
        self.config.ollama_url = clean
        save_state({"ollama_url": clean})
        self._models_cache.pop("ollama", None)

        def _probe() -> None:
            models = list_ollama_models(self.config)
            self._models_cache["ollama"] = models
            if models and not self.config.ollama_model:
                self.config.ollama_model = models[0]
            status = f"Found {len(models)} model(s): {', '.join(models[:3])}" if models else f"No models found at {resolve_ollama_url(self.config)}"
            self._push_state(ollamaStatus=status, ollamaUrl=resolve_ollama_url(self.config))

        threading.Thread(target=_probe, daemon=True).start()

    def finish_wizard(self, payload: dict) -> None:
        backend = str(payload.get("backend", "gemini"))
        self.config.switch_backend(backend)
        self.config.dry_run = bool(payload.get("dryRun", True))

        gem_key = str(payload.get("geminiKey", "")).strip()
        ant_key = str(payload.get("anthropicKey", "")).strip()
        oai_key = str(payload.get("openaiKey", "")).strip()
        oll_url = str(payload.get("ollamaUrl", "")).strip() or "http://127.0.0.1:11434"

        self.config.gemini_auth = str(payload.get("geminiAuth", "api_key"))
        self.config.claude_auth = str(payload.get("claudeAuth", "subscription"))
        self.config.openai_auth = str(payload.get("openaiAuth", "subscription"))
        self.config.ollama_url = oll_url

        save_data: dict[str, object] = {
            "onboarding_done": True,
            "backend": self.config.backend,
            "theme": self.theme_name,
            "gemini_auth": self.config.gemini_auth,
            "claude_auth": self.config.claude_auth,
            "openai_auth": self.config.openai_auth,
            "ollama_url": oll_url,
        }
        if gem_key:
            self.config.gemini_api_key = gem_key
            save_data["gemini_api_key"] = gem_key
        if ant_key:
            self.config.anthropic_api_key = ant_key
            save_data["anthropic_api_key"] = ant_key
        if oai_key:
            self.config.openai_api_key = oai_key
            save_data["openai_api_key"] = oai_key

        save_state(save_data)
        self._models_cache.clear()
        self.set_view("idle")

    def select_model(self, model: str) -> None:
        clean = model.strip()
        if not clean:
            return
        if self.config.backend == "gemini":
            self.config.gemini_model = clean
            self.config.model = None
            save_state({"gemini_model": clean})
        elif self.config.backend == "claude":
            self.config.claude_model = clean
            self.config.model = None
            save_state({"claude_model": clean})
        elif self.config.backend == "openai":
            self.config.openai_model = clean
            self.config.model = None
            save_state({"openai_model": clean})
        elif self.config.backend == "ollama":
            self.config.ollama_model = clean
            self.config.model = None
            save_state({"ollama_model": clean})
        else:
            self.config.model = clean
        self._push_state()
        self._push_log(f"Model -> {self.config.backend} ({clean})")

    def switch_backend(self, name: str, model: str | None = None) -> None:
        b = name.lower()
        if b in ("codex", "chatgpt"):
            b = "openai"

        if b == "gemini":
            ok = bool(resolve_gemini_api_key(self.config) or shutil.which("gemini.cmd") or shutil.which("gemini"))
            if not ok:
                self.set_view("acting")
                self._push_log("No GEMINI_API_KEY saved yet. Click ? to paste your key.")
                return
        elif b == "claude":
            ok = bool(resolve_anthropic_api_key(self.config) or shutil.which("claude.cmd") or shutil.which("claude"))
            if not ok:
                self.set_view("acting")
                self._push_log("No Claude Code CLI or ANTHROPIC_API_KEY configured. Click ? to set up.")
                return
        elif b == "openai":
            ok = bool(resolve_openai_api_key(self.config) or shutil.which("codex.cmd") or shutil.which("codex"))
            if not ok:
                self.set_view("acting")
                self._push_log("No Codex CLI (ChatGPT subscription) or OPENAI_API_KEY configured. Click ? to set up.")
                return
        elif b == "ollama":
            self._models_cache.pop("ollama", None)
            models = list_ollama_models(self.config)
            self._models_cache["ollama"] = models
            if not models:
                self.set_view("acting")
                self._push_log(f"No Ollama models found at {resolve_ollama_url(self.config)}. Start Ollama or update URL in Setup (?).")
                return
            if not self.config.ollama_model or self.config.ollama_model not in models:
                self.config.ollama_model = models[0]

        self.config.switch_backend(b, model=model)
        save_state({"backend": self.config.backend})
        self._push_state()
        self._push_log(f"Switched to {self.config.backend} ({self.config.active_model() or 'default'})")
        if self.config.speak_replies:
            speak_windows(f"Switched to {self.config.backend}")

    def toggle_dry_run(self) -> None:
        self.config.dry_run = not self.config.dry_run
        self._push_state()

    def toggle_theme(self, target: str | None = None) -> None:
        if target in ("daylight", "twilight"):
            self.theme_name = target
        else:
            self.theme_name = "twilight" if self.theme_name == "daylight" else "daylight"
        save_state({"theme": self.theme_name})
        self._push_state()

    def toggle_mic(self) -> None:
        if self.view_state == "wizard":
            return
        if self.recorder.is_recording:
            self.ptt_stop()
        else:
            self.ptt_start()

    def cancel_mic(self) -> None:
        self.recorder.stop()
        if self.view_state == "listening":
            self.set_view("mini" if self._stay_mini else "idle")
        elif self._stay_mini:
            self._push_state(miniStatus="")

    def _interrupt_active_task(self, reason: str | None = None) -> int:
        """Immediately stop any running task and advance the generation counter."""
        with self._gen_lock:
            self._task_gen += 1
            gen = self._task_gen
            prev = self._active_stop
            self.stop_signal.trigger()
            if prev is not None:
                prev.trigger()
        self.resolve_confirm(False)
        if reason:
            self._push_log(reason)
        return gen

    def ptt_start(self) -> None:
        if self.view_state == "wizard":
            return
        # Barge-in: speaking mid-task immediately stops whatever Bungee is currently doing
        if self.busy_lock.locked():
            self._interrupt_active_task("Interrupted current task — listening to new instruction...")
        if self.recorder.start():
            if self._stay_mini:
                self._push_state(miniStatus="Listening...")
            else:
                self.set_view("listening")

    def ptt_stop(self) -> None:
        audio = self.recorder.stop()
        if audio.size == 0:
            if self._stay_mini:
                self._push_state(miniStatus="")
            elif self.view_state == "listening":
                self.set_view("idle")
            return
        gen = self._interrupt_active_task()
        if self._stay_mini:
            self._push_state(miniStatus="Transcribing...")
        else:
            self.set_view("acting")
            self._push_state(statusText="Transcribing...")

        def _worker() -> None:
            t0 = time.perf_counter()
            transcript = self.transcriber.transcribe(audio)
            ms = int((time.perf_counter() - t0) * 1000)
            with self._gen_lock:
                if gen != self._task_gen:
                    return
            if not transcript:
                self._push_log("(no speech detected)")
                self._push_state(statusText="Ready", miniStatus="")
                return
            self._push_log(f"Heard ({ms} ms): {transcript}")
            self._run_text_in_worker(transcript, gen=gen)

        threading.Thread(target=_worker, daemon=True).start()

    def submit_text(self, text: str) -> None:
        clean = text.strip()
        if not clean:
            return
        was_busy = self.busy_lock.locked()
        gen = self._interrupt_active_task("Switching to latest instruction..." if was_busy else None)
        self._push_log(f"You: {clean}")
        threading.Thread(target=self._run_text_in_worker, args=(clean, gen), daemon=True).start()

    def emergency_stop(self) -> None:
        self._interrupt_active_task("Emergency stop triggered.")
        self._push_state(statusText="Stopped (Esc x2)", miniStatus="")

    def resolve_confirm(self, approved: bool) -> None:
        if self._pending_confirm is not None:
            done, result = self._pending_confirm
            self._pending_confirm = None
            result["ok"] = bool(approved)
            done.set()
            self.set_view("mini" if self._stay_mini else "acting")

    def _ask_confirm_from_worker(self, reason: str, action) -> bool:
        done = threading.Event()
        result = {"ok": False}
        self._pending_confirm = (done, result)
        self.view_state = "safety"
        self._resize_for_view("safety")
        _style_bungee_windows(pill=False)
        self._push_state(safetyText=f"{reason} — Action: {action.raw}")
        done.wait()
        return result["ok"]

    def _run_text_in_worker(self, text: str, gen: int | None = None) -> None:
        low = text.strip().lower().rstrip(".!?")
        if low in ("/twilight", "twilight mode", "dark mode"):
            self.toggle_theme("twilight")
            return
        if low in ("/daylight", "daylight mode", "light mode"):
            self.toggle_theme("daylight")
            return
        if low in ("/setup", "open setup"):
            self.open_setup()
            return
        if low in ("/clear", "clear history", "new session", "forget history"):
            self.session_history.clear()
            self._push_log("Cleared session history.")
            return

        m = _SWITCH_RE.match(low)
        if m:
            self.switch_backend(m.group(1).lower(), m.group(2) if m.group(2) else None)
            return

        with self.busy_lock:
            with self._gen_lock:
                if gen is not None and gen != self._task_gen:
                    return
                task_stop = StopSignal()
                self._active_stop = task_stop
                self.stop_signal = task_stop
            if not self._stay_mini:
                self.set_view("acting")
            instant = match_instant_command(text)
            if instant is not None:
                self._push_state(statusText="Instant action", miniStatus="Acting...")
                for act in instant:
                    _, status = execute_action(
                        act,
                        None,
                        dry_run=self.config.dry_run,
                        confirm_risky=self.config.confirm_risky,
                        speak_replies=self.config.speak_replies,
                        stop_signal=task_stop,
                        confirm_fn=self._ask_confirm_from_worker,
                    )
                    self._push_log(f"> {act.raw} -> {status}")
                self.session_history.append(f'Turn: "{text}" [done] -> ' + "; ".join(a.raw for a in instant))
                if len(self.session_history) > 12:
                    del self.session_history[:-12]
                if not task_stop.is_stopped:
                    self._push_state(statusText="Done", miniStatus="")
                return

            self._push_state(statusText=f"Planning via {self.config.backend}...", miniStatus="Thinking...")
            try:
                run_agent_task(
                    text,
                    self.config,
                    stop_signal=task_stop,
                    log=self._push_log,
                    confirm_fn=self._ask_confirm_from_worker,
                    session_history=self.session_history,
                )
                if not task_stop.is_stopped:
                    self._push_state(statusText="Done", miniStatus="")
            except Exception as exc:
                if not task_stop.is_stopped:
                    self._push_log(f"Error: {exc}")
                    self._push_state(statusText="Error", miniStatus="")

    def quit_app(self) -> None:
        self.stop_signal.trigger()
        self.resolve_confirm(False)
        self.hotkeys.stop()
        if self.window is not None:
            self.window.destroy()

    def run(self) -> int:
        html_path = _find_dock_html()
        w, h = _VIEW_SIZES[self.view_state]
        sw, sh = _screen_size()
        x = max(20, (sw - w) // 2)
        y = max(20, (sh - h) // 2) if self.view_state == "wizard" else max(20, sh - h - 76)

        self.window = webview.create_window(
            "bungee",
            url=html_path.as_uri(),
            js_api=_JsBridge(self),
            width=w,
            height=h,
            x=x,
            y=y,
            frameless=True,
            easy_drag=False,
            on_top=True,
            resizable=False,
            shadow=True,
            background_color="#F8FAFC" if self.theme_name == "daylight" else "#121E30",
        )
        self.hotkeys.start()
        try:
            webview.start(gui="edgechromium")
        finally:
            self.hotkeys.stop()
        return 0


def launch_ui(config: Config, *, theme: str = "daylight", force_setup: bool = False, skip_setup: bool = False) -> int:
    app = BungeeWebApp(config, theme=theme, force_setup=force_setup, skip_setup=skip_setup)
    return app.run()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="bungee-ui", description="Launch the BUNGEE Refract floating Windows dock.")
    p.add_argument("--backend", choices=["claude", "gemini", "openai", "codex", "ollama"], default="gemini")
    p.add_argument("--model", default="")
    p.add_argument("--ollama-url", default="http://127.0.0.1:11434")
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
        backend="openai" if args.backend == "codex" else args.backend,
        model=args.model or None,
        ollama_url=args.ollama_url,
        whisper_model=args.whisper_model,
        language=None if args.language == "auto" else args.language,
        hotkey=args.hotkey,
        dry_run=args.dry_run,
        speak_replies=args.speak,
    )
    return launch_ui(cfg, theme=args.theme, force_setup=args.setup, skip_setup=args.skip_setup)


if __name__ == "__main__":
    raise SystemExit(main())
