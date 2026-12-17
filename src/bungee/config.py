from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Config:
    backend: str = "gemini"            # "gemini" | "claude" | "openai" | "ollama"
    model: str | None = None           # Optional explicit model override for current backend
    claude_model: str | None = "sonnet"
    gemini_model: str | None = "gemini-3.5-flash-lite"
    openai_model: str | None = "default"
    ollama_model: str | None = None    # Auto-detected from local Ollama /api/tags
    ollama_url: str = "http://127.0.0.1:11434"
    gemini_api_key: str | None = None
    anthropic_api_key: str | None = None
    openai_api_key: str | None = None
    claude_auth: str = "subscription"  # "subscription" | "api_key"
    openai_auth: str = "subscription"  # "subscription" | "api_key"
    gemini_auth: str = "api_key"       # "api_key" | "cli"
    whisper_model: str = "base.en"     # faster-whisper model name ("tiny.en", "base.en", "base", "small")
    language: str | None = "en"        # ISO-639-1 code or None for auto-detect
    hotkey: str = "ctrl+space"         # "ctrl+space" | "right_alt"
    dry_run: bool = False              # True = plan and print without clicking/typing
    confirm_risky: bool = True         # Ask before risky clicks/keys/deletes/sends
    speak_replies: bool = False        # Speak "say" / "done" replies using Windows TTS
    max_steps: int = 10                # Max observe->plan->act turns per voice request
    screenshot_max_width: int = 1024   # Downscale screenshots for fast vision encoding
    timeout_seconds: int = 35          # Planner timeout per turn

    def active_model(self) -> str | None:
        if self.model:
            return self.model
        if self.backend == "claude":
            return self.claude_model
        if self.backend == "gemini":
            return self.gemini_model
        if self.backend in ("openai", "codex"):
            return self.openai_model
        if self.backend == "ollama":
            return self.ollama_model
        return None

    def switch_backend(self, new_backend: str, model: str | None = None) -> None:
        b = new_backend.lower()
        if b in ("codex", "chatgpt"):
            b = "openai"
        self.backend = b
        self.model = model

