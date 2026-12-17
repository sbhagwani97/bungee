from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Config:
    backend: str = "gemini"            # "gemini" | "claude" | "codex"
    model: str | None = None           # Optional explicit model override for current backend
    claude_model: str | None = "sonnet"
    gemini_model: str | None = "gemini-3.5-flash-lite"
    codex_model: str | None = None
    gemini_api_key: str | None = None  # Free-tier or paid Gemini API key (optional if env/state set)
    whisper_model: str = "base.en"     # faster-whisper model name ("tiny.en", "base.en", "base", "small")
    language: str | None = "en"        # ISO-639-1 code or None for auto-detect
    hotkey: str = "ctrl+space"         # "ctrl+space" | "right_alt"
    dry_run: bool = False              # True = plan and print without clicking/typing
    confirm_risky: bool = True         # Ask before risky clicks/keys/deletes/sends
    speak_replies: bool = False        # Speak "say" / "done" replies using Windows TTS
    max_steps: int = 5                 # Max observe->plan->act turns per voice request
    screenshot_max_width: int = 1280   # Downscale screenshots for speed
    timeout_seconds: int = 45          # CLI planner timeout per turn

    def active_model(self) -> str | None:
        if self.model:
            return self.model
        if self.backend == "claude":
            return self.claude_model
        if self.backend == "gemini":
            return self.gemini_model
        if self.backend == "codex":
            return self.codex_model
        return None

    def switch_backend(self, new_backend: str, model: str | None = None) -> None:
        self.backend = new_backend.lower()
        self.model = model

