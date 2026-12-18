from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from typing import Any

import sounddevice as sd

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
from .ui import load_saved_state, needs_onboarding, save_state
from .voice import HotkeyController, LocalTranscriber, PushToTalkRecorder

_RICH_TAG_RE = re.compile(r"\[/?[a-zA-Z0-9_ =#-]+\]")
_SWITCH_RE = re.compile(
    r"^(?:/|switch(?:\s+backend)?\s+to\s+|use\s+)(claude|gemini|openai|codex|chatgpt|ollama)(?:\s+([a-z0-9._:-]+))?\.?$",
    re.I,
)


def _strip_rich(msg: str) -> str:
    return _RICH_TAG_RE.sub("", msg)


def _classify_log(clean: str) -> str:
    low = clean.lower()
    if low.startswith("you:"):
        return "user"
    if low.startswith("heard"):
        return "heard"
    if low.startswith("> ") or low.startswith("step "):
        return "step"
    if low.startswith("error:") or "error" in low[:16]:
        return "error"
    return "info"


class BungeeBridge:
    """Headless stdio JSON-RPC bridge for the Electron desktop UI."""

    def __init__(self, config: Config, *, out_stream=None) -> None:
        enable_dpi_awareness()
        self.config = config
        self._out = out_stream or sys.__stdout__
        self._out_lock = threading.Lock()
        self._gen_lock = threading.Lock()
        self._busy_lock = threading.Lock()
        self._task_gen = 0
        self._log_seq = 0
        self._active_stop: StopSignal | None = None
        self.stop_signal = StopSignal()
        self.session_history: list[str] = []
        self._pending_confirm: tuple[threading.Event, dict[str, bool]] | None = None
        self._models_cache: dict[str, list[str]] = {}
        self._running = True

        # Load persisted settings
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
        if saved.get("backend") in ("gemini", "claude", "openai", "codex", "ollama"):
            self.config.switch_backend(saved["backend"])
        if saved.get("hotkey") in ("ctrl+space", "right_alt"):
            self.config.hotkey = saved["hotkey"]
        if saved.get("whisper_model") in ("tiny.en", "base.en", "small.en", "base"):
            self.config.whisper_model = saved["whisper_model"]
        if "dry_run" in saved:
            self.config.dry_run = bool(saved["dry_run"])
        if "confirm_risky" in saved:
            self.config.confirm_risky = bool(saved["confirm_risky"])
        if "speak_replies" in saved:
            self.config.speak_replies = bool(saved["speak_replies"])

        self.theme: str = saved.get("theme", "system")
        if self.theme not in ("system", "daylight", "twilight"):
            self.theme = "system"
        self.auto_hide: bool = bool(saved.get("auto_hide", False))
        self.onboarding_done: bool = not needs_onboarding()

        # Live runtime state
        self.phase: str = "idle"  # "idle" | "listening" | "transcribing" | "acting" | "safety" | "done" | "error"
        self.status_text: str = "Ready"
        self.current_step: str = ""
        self.last_transcript: str = ""
        self.safety_request: dict[str, str] | None = None
        self.whisper_ready: bool = False
        self.whisper_error: str = ""
        self.hw: dict[str, str] = {
            "mic": "Checking...",
            "screen": "Checking...",
            "claudeCli": "Checking...",
            "codexCli": "Checking...",
            "geminiCli": "Checking...",
            "ollama": "Checking...",
        }

        self.recorder = PushToTalkRecorder(on_level=self._emit_audio_level, bands=16)
        self.transcriber = LocalTranscriber(model_size=self.config.whisper_model, language=self.config.language)
        self.hotkeys: HotkeyController | None = None
        self._start_hotkeys()

    def _start_hotkeys(self) -> None:
        if self.hotkeys is not None:
            try:
                self.hotkeys.stop()
            except Exception:
                pass
        self.hotkeys = HotkeyController(
            self.config.hotkey,
            on_ptt_start=self.ptt_start,
            on_ptt_stop=self.ptt_stop,
            on_emergency_stop=self.emergency_stop,
        )
        self.hotkeys.start()

    def emit(self, payload: dict[str, Any]) -> None:
        line = json.dumps(payload, ensure_ascii=False)
        with self._out_lock:
            try:
                self._out.write(line + "\n")
                self._out.flush()
            except Exception:
                pass

    def _emit_audio_level(self, levels: list[float], rms: float) -> None:
        self.emit({"type": "audio_level", "levels": levels, "rms": rms})

    def _provider_readiness(self) -> dict[str, bool]:
        has_gem_cli = bool(shutil.which("gemini.cmd") or shutil.which("gemini"))
        has_cla_cli = bool(shutil.which("claude.cmd") or shutil.which("claude"))
        has_cod_cli = bool(shutil.which("codex.cmd") or shutil.which("codex"))
        ollama_models = self._models_cache.get("ollama", [])
        return {
            "gemini": bool(resolve_gemini_api_key(self.config) or has_gem_cli),
            "claude": bool(resolve_anthropic_api_key(self.config) or has_cla_cli),
            "openai": bool(resolve_openai_api_key(self.config) or has_cod_cli),
            "ollama": len(ollama_models) > 0,
        }

    def snapshot(self) -> dict[str, Any]:
        models = self._models_cache.get(self.config.backend)
        if not models:
            models = list_available_models(self.config.backend, self.config)
            self._models_cache[self.config.backend] = models
        return {
            "phase": self.phase,
            "backend": self.config.backend,
            "model": self.config.active_model() or (models[0] if models else ""),
            "models": models,
            "dryRun": self.config.dry_run,
            "confirmRisky": self.config.confirm_risky,
            "speakReplies": self.config.speak_replies,
            "theme": self.theme,
            "autoHide": self.auto_hide,
            "hotkey": self.config.hotkey,
            "whisperModel": self.config.whisper_model,
            "whisperReady": self.whisper_ready,
            "whisperError": self.whisper_error,
            "onboardingDone": self.onboarding_done,
            "statusText": self.status_text,
            "currentStep": self.current_step,
            "lastTranscript": self.last_transcript,
            "safetyRequest": self.safety_request,
            "providersReady": self._provider_readiness(),
            "geminiAuth": self.config.gemini_auth,
            "claudeAuth": self.config.claude_auth,
            "openaiAuth": self.config.openai_auth,
            "hasGeminiKey": bool(resolve_gemini_api_key(self.config)),
            "hasAnthropicKey": bool(resolve_anthropic_api_key(self.config)),
            "hasOpenaiKey": bool(resolve_openai_api_key(self.config)),
            "ollamaUrl": resolve_ollama_url(self.config),
            "ollamaModels": self._models_cache.get("ollama", []),
            "hw": dict(self.hw),
            "historyCount": len(self.session_history),
        }

    def push_state(self) -> None:
        self.emit({"type": "state", "data": self.snapshot()})

    def push_log(self, msg: str) -> None:
        clean = _strip_rich(msg).strip()
        if not clean:
            return
        self._log_seq += 1
        kind = _classify_log(clean)
        if kind == "step":
            self.current_step = clean.lstrip("> ").strip()
        elif kind == "info" and self.phase == "acting":
            self.current_step = clean
        self.emit(
            {
                "type": "log",
                "entry": {
                    "id": self._log_seq,
                    "ts": time.strftime("%H:%M:%S"),
                    "kind": kind,
                    "text": clean,
                },
            }
        )
        if kind == "step":
            self.push_state()

    def probe_hardware(self) -> None:
        def _probe() -> None:
            try:
                mic = f"Connected — {sd.query_devices(kind='input')['name'][:42]}"
            except Exception:
                mic = "No input microphone detected"
            try:
                s = capture_screen(max_width=640, include_uia=False)
                scr = f"{s.screen_width} × {s.screen_height} display"
            except Exception:
                scr = "Screen capture unavailable"
            gem = "Gemini CLI installed" if (shutil.which("gemini.cmd") or shutil.which("gemini")) else "CLI not detected"
            cla = "Claude CLI installed" if (shutil.which("claude.cmd") or shutil.which("claude")) else "CLI not detected"
            cod = "Codex CLI installed" if (shutil.which("codex.cmd") or shutil.which("codex")) else "CLI not detected"
            ollama_models = list_ollama_models(self.config)
            self._models_cache["ollama"] = ollama_models
            oll = (
                f"{len(ollama_models)} local model(s): {', '.join(ollama_models[:3])}"
                if ollama_models
                else "Not reachable"
            )
            self.hw = {
                "mic": mic,
                "screen": scr,
                "geminiCli": gem,
                "claudeCli": cla,
                "codexCli": cod,
                "ollama": oll,
            }
            self.push_state()

        threading.Thread(target=_probe, daemon=True).start()

    def preload_whisper(self) -> None:
        def _load() -> None:
            try:
                self.transcriber.load()
                self.whisper_ready = True
                self.whisper_error = ""
                self.push_log(f"Local Whisper ({self.config.whisper_model}) ready.")
                self.push_state()
            except Exception as exc:
                self.whisper_ready = False
                self.whisper_error = str(exc)
                self.push_log(f"Error: Whisper failed to load: {exc}")
                self.push_state()

        threading.Thread(target=_load, daemon=True).start()

    def _interrupt_active_task(self, reason: str | None = None) -> int:
        with self._gen_lock:
            self._task_gen += 1
            gen = self._task_gen
            prev = self._active_stop
            self.stop_signal.trigger()
            if prev is not None:
                prev.trigger()
        self.resolve_confirm(False)
        if reason:
            self.push_log(reason)
        return gen

    def ptt_start(self) -> None:
        if self._busy_lock.locked():
            self._interrupt_active_task("Interrupted current task — listening...")
        if self.recorder.start():
            self.phase = "listening"
            self.status_text = "Listening..."
            self.current_step = ""
            self.push_state()

    def ptt_stop(self) -> None:
        audio = self.recorder.stop()
        if audio.size == 0:
            if self.phase == "listening":
                self.phase = "idle"
                self.status_text = "Ready"
                self.push_state()
            return
        gen = self._interrupt_active_task()
        self.phase = "transcribing"
        self.status_text = "Transcribing..."
        self.current_step = "Running local Whisper"
        self.push_state()

        def _worker() -> None:
            t0 = time.perf_counter()
            try:
                transcript = self.transcriber.transcribe(audio)
            except Exception as exc:
                self.phase = "error"
                self.status_text = "Transcription error"
                self.current_step = str(exc)
                self.push_log(f"Error: {exc}")
                self.push_state()
                return
            ms = int((time.perf_counter() - t0) * 1000)
            with self._gen_lock:
                if gen != self._task_gen:
                    return
            if not transcript:
                self.phase = "idle"
                self.status_text = "Ready"
                self.current_step = ""
                self.push_log("(no speech detected)")
                self.push_state()
                return
            self.last_transcript = transcript
            self.push_log(f"Heard ({ms} ms): {transcript}")
            self._run_text_in_worker(transcript, gen=gen)

        threading.Thread(target=_worker, daemon=True).start()

    def toggle_mic(self) -> None:
        if self.recorder.is_recording:
            self.ptt_stop()
        else:
            self.ptt_start()

    def cancel_mic(self) -> None:
        self.recorder.stop()
        if self.phase == "listening":
            self.phase = "idle"
            self.status_text = "Ready"
            self.current_step = ""
            self.push_state()

    def submit_text(self, text: str) -> None:
        clean = text.strip()
        if not clean:
            return
        was_busy = self._busy_lock.locked()
        gen = self._interrupt_active_task("Switching to latest instruction..." if was_busy else None)
        self.last_transcript = clean
        self.push_log(f"You: {clean}")
        threading.Thread(target=self._run_text_in_worker, args=(clean, gen), daemon=True).start()

    def emergency_stop(self) -> None:
        self.recorder.stop()
        self._interrupt_active_task("Emergency stop triggered.")
        self.phase = "idle"
        self.status_text = "Stopped"
        self.current_step = ""
        self.push_state()

    def dismiss_status(self) -> None:
        if self.phase in ("done", "error"):
            self.phase = "idle"
            self.status_text = "Ready"
            self.current_step = ""
            self.push_state()

    def resolve_confirm(self, approved: bool) -> None:
        if self._pending_confirm is not None:
            done, result = self._pending_confirm
            self._pending_confirm = None
            result["ok"] = bool(approved)
            self.safety_request = None
            if self.phase == "safety":
                self.phase = "acting" if approved else "idle"
                self.status_text = "Continuing..." if approved else "Action cancelled"
            done.set()
            self.push_state()

    def _ask_confirm_from_worker(self, reason: str, action) -> bool:
        done = threading.Event()
        result = {"ok": False}
        self._pending_confirm = (done, result)
        self.phase = "safety"
        self.status_text = "Confirm action"
        self.safety_request = {
            "reason": reason,
            "action": getattr(action, "raw", str(action)),
        }
        self.push_state()
        done.wait()
        return result["ok"]

    def _run_text_in_worker(self, text: str, gen: int | None = None) -> None:
        low = text.strip().lower().rstrip(".!?")
        if low in ("/twilight", "twilight mode", "dark mode"):
            self.set_setting("theme", "twilight")
            return
        if low in ("/daylight", "daylight mode", "light mode"):
            self.set_setting("theme", "daylight")
            return
        if low in ("/dry-run", "dry run mode"):
            self.set_setting("dryRun", True)
            return
        if low in ("/live", "live mode"):
            self.set_setting("dryRun", False)
            return
        if low in ("/clear", "clear history", "new session"):
            self.session_history.clear()
            self.push_log("Cleared session history.")
            self.push_state()
            return

        m = _SWITCH_RE.match(low)
        if m:
            self.switch_backend(m.group(1).lower(), m.group(2) if m.group(2) else None)
            return

        with self._busy_lock:
            with self._gen_lock:
                if gen is not None and gen != self._task_gen:
                    return
                task_stop = StopSignal()
                self._active_stop = task_stop
                self.stop_signal = task_stop

            self.phase = "acting"
            instant = match_instant_command(text)
            if instant is not None:
                self.status_text = "Running instant command"
                self.current_step = instant[0].raw
                self.push_state()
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
                    self.push_log(f"> {act.raw} -> {status}")
                self.session_history.append(f'Turn: "{text}" [done] -> ' + "; ".join(a.raw for a in instant))
                if len(self.session_history) > 12:
                    del self.session_history[:-12]
                if not task_stop.is_stopped:
                    self.phase = "done"
                    self.status_text = "Done"
                    self.push_state()
                return

            self.status_text = f"Planning with {self.config.backend.title()}"
            self.current_step = "Reading screen..."
            self.push_state()
            try:
                run_agent_task(
                    text,
                    self.config,
                    stop_signal=task_stop,
                    log=self.push_log,
                    confirm_fn=self._ask_confirm_from_worker,
                    session_history=self.session_history,
                )
                if not task_stop.is_stopped:
                    self.phase = "done"
                    self.status_text = "Done"
                    self.push_state()
            except Exception as exc:
                if not task_stop.is_stopped:
                    self.phase = "error"
                    self.status_text = "Something went wrong"
                    self.current_step = str(exc)
                    self.push_log(f"Error: {exc}")
                    self.push_state()

    def switch_backend(self, name: str, model: str | None = None) -> None:
        b = name.lower()
        if b in ("codex", "chatgpt"):
            b = "openai"
        if b == "ollama":
            self._models_cache.pop("ollama", None)
            models = list_ollama_models(self.config)
            self._models_cache["ollama"] = models
            if models and (not self.config.ollama_model or self.config.ollama_model not in models):
                self.config.ollama_model = models[0]
        self.config.switch_backend(b, model=model)
        save_state({"backend": self.config.backend})
        self.push_log(f"Switched provider to {self.config.backend} ({self.config.active_model() or 'default'})")
        if self.config.speak_replies:
            speak_windows(f"Switched to {self.config.backend}")
        self.push_state()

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
        self.push_log(f"Model set to {clean}")
        self.push_state()

    def set_setting(self, key: str, value: Any) -> None:
        if key == "theme" and value in ("system", "daylight", "twilight"):
            self.theme = value
            save_state({"theme": value})
        elif key == "autoHide":
            self.auto_hide = bool(value)
            save_state({"auto_hide": self.auto_hide})
        elif key == "dryRun":
            self.config.dry_run = bool(value)
            save_state({"dry_run": self.config.dry_run})
        elif key == "confirmRisky":
            self.config.confirm_risky = bool(value)
            save_state({"confirm_risky": self.config.confirm_risky})
        elif key == "speakReplies":
            self.config.speak_replies = bool(value)
            save_state({"speak_replies": self.config.speak_replies})
        elif key == "hotkey" and value in ("ctrl+space", "right_alt"):
            self.config.hotkey = value
            save_state({"hotkey": value})
            self._start_hotkeys()
        elif key == "whisperModel" and value in ("tiny.en", "base.en", "small.en", "base"):
            self.config.whisper_model = value
            save_state({"whisper_model": value})
            self.transcriber = LocalTranscriber(model_size=value, language=self.config.language)
            self.whisper_ready = False
            self.preload_whisper()
        self.push_state()

    def save_provider(self, payload: dict[str, Any]) -> None:
        provider = str(payload.get("provider", "")).lower()
        save_data: dict[str, Any] = {}
        if provider == "gemini":
            auth = payload.get("auth")
            if auth in ("api_key", "cli"):
                self.config.gemini_auth = auth
                save_data["gemini_auth"] = auth
            if "apiKey" in payload and str(payload["apiKey"]).strip():
                k = str(payload["apiKey"]).strip()
                self.config.gemini_api_key = k
                save_data["gemini_api_key"] = k
        elif provider == "claude":
            auth = payload.get("auth")
            if auth in ("subscription", "api_key"):
                self.config.claude_auth = auth
                save_data["claude_auth"] = auth
            if "apiKey" in payload and str(payload["apiKey"]).strip():
                k = str(payload["apiKey"]).strip()
                self.config.anthropic_api_key = k
                save_data["anthropic_api_key"] = k
        elif provider == "openai":
            auth = payload.get("auth")
            if auth in ("subscription", "api_key"):
                self.config.openai_auth = auth
                save_data["openai_auth"] = auth
            if "apiKey" in payload and str(payload["apiKey"]).strip():
                k = str(payload["apiKey"]).strip()
                self.config.openai_api_key = k
                save_data["openai_api_key"] = k
        elif provider == "ollama":
            url = str(payload.get("ollamaUrl", "")).strip() or "http://127.0.0.1:11434"
            self.config.ollama_url = url
            save_data["ollama_url"] = url
            self._models_cache.pop("ollama", None)

        if save_data:
            save_state(save_data)
        self._models_cache.pop(provider, None)
        if payload.get("setActive"):
            self.switch_backend(provider)
        else:
            self.push_state()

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
            self.hw["ollama"] = (
                f"{len(models)} local model(s): {', '.join(models[:3])}"
                if models
                else f"No models found at {clean}"
            )
            self.push_state()

        threading.Thread(target=_probe, daemon=True).start()

    def finish_onboarding(self, payload: dict[str, Any]) -> None:
        if "backend" in payload:
            self.config.switch_backend(str(payload["backend"]))
        if "dryRun" in payload:
            self.config.dry_run = bool(payload["dryRun"])
        self.onboarding_done = True
        save_state(
            {
                "onboarding_done": True,
                "backend": self.config.backend,
                "dry_run": self.config.dry_run,
            }
        )
        self.push_state()

    def handle_command(self, msg: dict[str, Any]) -> None:
        cmd = str(msg.get("cmd", ""))
        args = msg.get("args") or {}
        if cmd == "get_state":
            self.push_state()
        elif cmd == "probe_hardware":
            self.probe_hardware()
        elif cmd == "switch_backend":
            self.switch_backend(str(args.get("name", "gemini")), args.get("model"))
        elif cmd == "select_model":
            self.select_model(str(args.get("model", "")))
        elif cmd == "toggle_dry_run":
            self.set_setting("dryRun", not self.config.dry_run)
        elif cmd == "set_setting":
            self.set_setting(str(args.get("key", "")), args.get("value"))
        elif cmd == "save_provider":
            self.save_provider(args)
        elif cmd == "detect_ollama":
            self.detect_ollama(str(args.get("url", self.config.ollama_url)))
        elif cmd == "launch_claude_login":
            if os.name == "nt":
                subprocess.Popen(
                    ["powershell", "-NoExit", "-Command", "claude auth login"],
                    creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
                )
        elif cmd == "launch_codex_login":
            if os.name == "nt":
                subprocess.Popen(
                    ["powershell", "-NoExit", "-Command", "codex login"],
                    creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
                )
        elif cmd == "launch_gemini_login":
            if os.name == "nt":
                subprocess.Popen(
                    ["powershell", "-NoExit", "-Command", "gemini"],
                    creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
                )
        elif cmd == "open_url":
            url = str(args.get("url", ""))
            if url.startswith(("https://", "http://")):
                webbrowser.open(url)
        elif cmd == "finish_onboarding":
            self.finish_onboarding(args)
        elif cmd == "toggle_mic":
            self.toggle_mic()
        elif cmd == "ptt_start":
            self.ptt_start()
        elif cmd == "ptt_stop":
            self.ptt_stop()
        elif cmd == "cancel_mic":
            self.cancel_mic()
        elif cmd == "submit_text":
            self.submit_text(str(args.get("text", "")))
        elif cmd == "emergency_stop":
            self.emergency_stop()
        elif cmd == "dismiss_status":
            self.dismiss_status()
        elif cmd == "resolve_confirm":
            self.resolve_confirm(bool(args.get("approved", False)))
        elif cmd == "clear_history":
            self.session_history.clear()
            self.push_log("Cleared session history.")
            self.push_state()
        elif cmd == "quit":
            self._running = False

    def run_loop(self) -> int:
        # Redirect default print() to stderr so stdout carries pure JSON events
        sys.stdout = sys.stderr
        self.push_state()
        self.probe_hardware()
        self.preload_whisper()
        try:
            for raw in sys.stdin:
                if not self._running:
                    break
                line = raw.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                    self.handle_command(msg)
                except Exception as exc:
                    self.emit({"type": "bridge_error", "message": str(exc)})
        finally:
            self.stop_signal.trigger()
            self.resolve_confirm(False)
            if self.hotkeys is not None:
                self.hotkeys.stop()
        return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="bungee-bridge", description="Bungee JSON-RPC stdio bridge for Electron UI.")
    p.add_argument("--backend", default=None)
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)
    cfg = Config()
    if args.backend:
        cfg.switch_backend(args.backend)
    if args.dry_run:
        cfg.dry_run = True
    bridge = BungeeBridge(cfg)
    return bridge.run_loop()


if __name__ == "__main__":
    raise SystemExit(main())
