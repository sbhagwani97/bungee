from __future__ import annotations

import json
import os
import shutil
import subprocess
from typing import Callable
import urllib.error
import urllib.request

from .actions import Action, parse_plan
from .capture import ScreenState, capture_screen
from .config import Config
from .executor import execute_action
from .safety import StopSignal

SYSTEM_PROMPT = """You are BUNGEE, a strict, action-oriented Windows desktop automation planner.
You receive the user's request, the current screenshot, and numbered UI Automation elements (#1, #2, ...) from the active target window.
Output ONLY valid action lines, one command per line. NEVER output markdown fences, commentary, or explanations outside commands.

Available commands:
- click #N                      (preferred when a matching UI element #N exists)
- click X Y [left|right|middle] (image pixel coordinates when no #N matches)
- double #N  |  double X Y
- rightclick #N  |  rightclick X Y
- move X Y
- drag X1 Y1 X2 Y2
- scroll [X Y] up|down|left|right [AMOUNT]
- type #N "text"                (click element #N then type text)
- type "text"                   (type at current focus)
- press KEY[+KEY]               (e.g. press enter, press ctrl+l, press alt+tab, press win)
- open "app or url"             (e.g. open "chrome", open "notepad", open "https://youtube.com")
- wait MS                       (e.g. wait 700 after opening an app or loading a page)
- say "short answer"            (ONLY for pure questions where no desktop action was requested)
- done "short verified summary" (ONLY after you visually confirm the goal succeeded on screen)

STRICT EXECUTION RULES (NEVER VIOLATE):
1. ACT, DO NOT CHAT: Whenever the user asks to type, reply, message, search, click, open, scroll, or interact with any app, you MUST emit real desktop actions (`click`, `type`, `press`, `open`). NEVER respond with only `say` + `done`.
2. COMPLETE THE FULL INTENT:
   - To type into a chat/search/input box: first `click` directly inside the visible text input area (prefer `#N` if listed, otherwise exact center X Y of the input box), then `type "exact text"`.
   - If the user asked to search, send, reply, or message someone (or says "and send" / "and submit"), also emit `press enter` (or click the Send/Search button) right after `type`.
3. VERIFY VISUALLY BEFORE `done`:
   - NEVER emit `done` on the same turn that you `click`, `type`, or `open` unless it is a trivial one-shot command. End the turn WITHOUT `done` so you receive a fresh screenshot on the next turn.
   - On the next turn, INSPECT THE NEW SCREENSHOT carefully. Did the text actually appear in the box? Did the page/app actually change?
   - If the previous `click` or `type` had NO visible effect on the screenshot, DO NOT emit `done`! Retry by clicking a better coordinate (or using `click X Y` directly on the input box interior) and typing again.
4. NEVER HALLUCINATE SUCCESS: Never claim you typed, clicked, or sent something unless you can literally see the result in the latest screenshot.
5. NO WAIT LOOPS & NO REPEATING FAILED CLICKS:
   - NEVER output a standalone `wait` turn if you already waited on the previous turn. Only use `wait` right after `open` or a navigation click in the SAME turn.
   - If clicking a coordinate did not change the screen, NEVER click the exact same X Y again — pick a different element, scroll, or use a keyboard shortcut (`ctrl+l`, `tab`, `open "url"`).
6. COORDINATE PRECISION: Image X Y coordinates are in the downscaled screenshot's pixel dimensions (given in the prompt). Always aim for the exact center of the target input field or button.
"""


def _build_user_prompt(
    user_request: str,
    screen: ScreenState,
    history: list[str],
    screenshot_path: str | None = None,
    session_history: list[str] | None = None,
) -> str:
    session_block = "\n".join(session_history[-8:]) if session_history else "(new session)"
    hist_block = "\n".join(f"- {h}" for h in history[-15:]) if history else "(none yet)"
    path_note = f"\nScreenshot file path (inspect with Read tool): {screenshot_path}\n" if screenshot_path else ""
    return (
        f"Recent session history (prior voice turns):\n{session_block}\n\n"
        f"Current user voice request: {user_request}\n"
        f"Active window: {screen.active_window or '(unknown)'}\n"
        f"Screenshot image size: {screen.image_width}x{screen.image_height}\n"
        f"{path_note}"
        f"Actions already taken for THIS request:\n{hist_block}\n\n"
        f"Interactive UI elements in active window:\n{screen.format_elements_prompt()}\n\n"
        "Respond with ONLY the next action line(s)."
    )


def _call_claude_stream_json(prompt: str, screen: ScreenState, config: Config) -> str:
    """Send image + text in a single turn via Claude Code stream-json with zero tools."""
    claude_bin = shutil.which("claude")
    if not claude_bin:
        raise RuntimeError("`claude` CLI not found on PATH. Install Claude Code or switch --backend.")

    cmd = [
        claude_bin,
        "-p",
        "--no-session-persistence",
        "--tools",
        "",
        "--input-format",
        "stream-json",
        "--output-format",
        "text",
        "--system-prompt",
        SYSTEM_PROMPT,
    ]
    model = config.active_model()
    if model:
        cmd.extend(["--model", model])

    payload = {
        "type": "user",
        "message": {
            "role": "user",
            "content": [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": screen.mime_type,
                        "data": screen.to_base64(),
                    },
                },
                {"type": "text", "text": prompt},
            ],
        },
    }

    proc = subprocess.run(
        cmd,
        input=json.dumps(payload) + "\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=config.timeout_seconds,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or f"claude exited with {proc.returncode}")
    return proc.stdout.strip()


def _call_claude_read_fallback(
    user_request: str,
    screen: ScreenState,
    history: list[str],
    config: Config,
    session_history: list[str] | None = None,
) -> str:
    """Fallback: save temp PNG and allow Claude Code only the Read tool to inspect it."""
    claude_bin = shutil.which("claude")
    if not claude_bin:
        raise RuntimeError("`claude` CLI not found on PATH.")

    img_path = screen.save_temp_png()
    try:
        prompt = _build_user_prompt(
            user_request, screen, history, screenshot_path=img_path, session_history=session_history
        )
        cmd = [
            claude_bin,
            "-p",
            "--no-session-persistence",
            "--tools",
            "Read",
            "--allowedTools",
            "Read",
            "--output-format",
            "text",
            "--system-prompt",
            SYSTEM_PROMPT,
        ]
        model = config.active_model()
        if model:
            cmd.extend(["--model", model])

        proc = subprocess.run(
            cmd,
            input=prompt,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=config.timeout_seconds,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or f"claude exited with {proc.returncode}")
        return proc.stdout.strip()
    finally:
        try:
            os.remove(img_path)
        except OSError:
            pass


_DEFAULT_GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.5-flash",
    "gemini-4-neon",
    "gemini-4-carbon",
    "gemini-flash-latest",
    "gemini-pro-latest",
]

_DEFAULT_CLAUDE_MODELS = [
    "sonnet",
    "haiku",
    "opus",
]

_DEFAULT_OPENAI_MODELS = [
    "default",
    "gpt-6.1-terra",
    "gpt-6.2-sol",
    "gpt-6.3-astra",
    "gpt-6-luna",
    "gpt-5.4",
    "gpt-5.3-codex",
    "gpt-5.2-codex",
    "gpt-5-codex",
    "o4-mini",
]


def resolve_ollama_url(config: Config) -> str:
    """Resolve local Ollama base URL from Config, env (OLLAMA_HOST / OLLAMA_BASE_URL), or saved state."""
    for env_name in ("OLLAMA_BASE_URL", "OLLAMA_HOST"):
        val = os.environ.get(env_name, "").strip()
        if val:
            url = val if val.startswith(("http://", "https://")) else f"http://{val}"
            return url.rstrip("/")
    try:
        from .ui import load_saved_state

        saved = str(load_saved_state().get("ollama_url", "")).strip()
        if saved:
            url = saved if saved.startswith(("http://", "https://")) else f"http://{saved}"
            return url.rstrip("/")
    except Exception:
        pass
    base = (config.ollama_url or "http://127.0.0.1:11434").strip()
    if not base.startswith(("http://", "https://")):
        base = f"http://{base}"
    return base.rstrip("/")


def list_ollama_models(config: Config) -> list[str]:
    """Query local Ollama server (/api/tags) and return all hosted model names."""
    url = f"{resolve_ollama_url(config)}/api/tags"
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        models = [str(m.get("name", "")).strip() for m in data.get("models", []) if m.get("name")]
        return models
    except Exception:
        return []


def list_openai_models(config: Config) -> list[str]:
    """Return latest OpenAI models, live-fetching from /v1/models when OPENAI_API_KEY is set."""
    api_key = resolve_openai_api_key(config)
    if not api_key:
        return list(_DEFAULT_OPENAI_MODELS)
    try:
        req = urllib.request.Request(
            "https://api.openai.com/v1/models",
            headers={"Authorization": f"Bearer {api_key}"},
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        skip_tokens = ("whisper", "tts", "dall-e", "image", "embed", "moderation", "audio", "transcribe", "realtime", "babbage", "davinci")
        live = [
            str(m.get("id", "")).strip()
            for m in data.get("data", [])
            if m.get("id")
            and str(m.get("id", "")).lower().startswith(("gpt-", "o1", "o3", "o4", "chatgpt-"))
            and not any(t in str(m.get("id", "")).lower() for t in skip_tokens)
        ]
        if not live:
            return list(_DEFAULT_OPENAI_MODELS)
        ordered = ["default"] + [m for m in _DEFAULT_OPENAI_MODELS if m != "default" and m in live]
        for m in sorted(live, reverse=True):
            if m not in ordered:
                ordered.append(m)
        return ordered
    except Exception:
        return list(_DEFAULT_OPENAI_MODELS)


def list_available_models(backend: str, config: Config) -> list[str]:
    """Return latest usable vision/planning models for the chosen backend."""
    b = backend.lower()
    if b == "claude":
        return list(_DEFAULT_CLAUDE_MODELS)
    if b in ("openai", "codex", "chatgpt"):
        return list_openai_models(config)
    if b == "ollama":
        return list_ollama_models(config)
    if b != "gemini":
        return []

    api_key = resolve_gemini_api_key(config)
    if not api_key:
        return list(_DEFAULT_GEMINI_MODELS)

    try:
        req = urllib.request.Request(
            "https://generativelanguage.googleapis.com/v1beta/models?pageSize=100",
            headers={"x-goog-api-key": api_key},
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        live: list[str] = []
        skip_tokens = ("tts", "image", "banana", "transcribe", "robotics", "embedding", "aqa")
        for m in data.get("models", []):
            methods = m.get("supportedGenerationMethods", [])
            name = str(m.get("name", "")).replace("models/", "")
            low = name.lower()
            if "generateContent" in methods and "gemini" in low and not any(t in low for t in skip_tokens):
                live.append(name)
        if not live:
            return list(_DEFAULT_GEMINI_MODELS)
        # Put curated latest models at the top, followed by remaining live models
        ordered = [m for m in _DEFAULT_GEMINI_MODELS if m in live]
        for m in reversed(live):
            if m not in ordered:
                ordered.append(m)
        return ordered
    except Exception:
        return list(_DEFAULT_GEMINI_MODELS)


def _resolve_saved_key(state_field: str, config_val: str | None, env_names: tuple[str, ...]) -> str | None:
    if config_val and config_val.strip():
        return config_val.strip()
    for env_name in env_names:
        val = os.environ.get(env_name, "").strip()
        if val:
            return val
    try:
        from .ui import load_saved_state

        saved = str(load_saved_state().get(state_field, "")).strip()
        if saved:
            return saved
    except Exception:
        pass
    return None


def resolve_gemini_api_key(config: Config) -> str | None:
    return _resolve_saved_key("gemini_api_key", config.gemini_api_key, ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY"))


def resolve_anthropic_api_key(config: Config) -> str | None:
    return _resolve_saved_key("anthropic_api_key", config.anthropic_api_key, ("ANTHROPIC_API_KEY",))


def resolve_openai_api_key(config: Config) -> str | None:
    return _resolve_saved_key("openai_api_key", config.openai_api_key, ("OPENAI_API_KEY",))


def _call_gemini_api(
    user_request: str,
    screen: ScreenState,
    history: list[str],
    config: Config,
    api_key: str,
    session_history: list[str] | None = None,
) -> str:
    """Call Google Gemini REST API directly with thinking disabled for low latency."""
    model = config.active_model() or "gemini-3.5-flash-lite"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    prompt = _build_user_prompt(user_request, screen, history, session_history=session_history)
    base_body = {
        "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"inline_data": {"mime_type": screen.mime_type, "data": screen.to_base64()}},
                    {"text": prompt},
                ],
            }
        ],
    }

    # Try with thinkingBudget=0 first for fastest response; fall back if a model disallows budget 0
    gen_configs = [
        {"temperature": 0.1, "maxOutputTokens": 256, "thinkingConfig": {"thinkingBudget": 0}},
        {"temperature": 0.1, "maxOutputTokens": 256},
    ]
    data = None
    last_err = ""
    for gcfg in gen_configs:
        body = {**base_body, "generationConfig": gcfg}
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=config.timeout_seconds) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                break
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300].replace(api_key, "***")
            last_err = f"Gemini API HTTP {exc.code}: {detail}"
            if exc.code == 400 and "thinking" in detail.lower():
                continue
            raise RuntimeError(last_err) from None
        except Exception as exc:
            raise RuntimeError(f"Gemini API request failed: {exc}") from None

    if data is None:
        raise RuntimeError(last_err or "Gemini API request failed.")

    candidates = data.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Gemini API returned no candidates: {str(data)[:200]}")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    return "\n".join(str(p.get("text", "")) for p in parts if p.get("text")).strip()


def _call_gemini_cli(
    user_request: str,
    screen: ScreenState,
    history: list[str],
    config: Config,
    session_history: list[str] | None = None,
) -> str:
    gemini_bin = shutil.which("gemini.cmd") or shutil.which("gemini")
    if not gemini_bin:
        raise RuntimeError("`gemini` CLI not found on PATH. Install @google/gemini-cli and sign in with your Google account.")

    img_path = screen.save_temp_png()
    try:
        # Gemini CLI supports @<filepath> to attach images/files directly in the prompt
        prompt = (
            f"@{img_path}\n\n"
            f"{SYSTEM_PROMPT}\n\n"
            + _build_user_prompt(user_request, screen, history, session_history=session_history)
        )
        cmd = [gemini_bin, "-p", prompt, "--output-format", "text", "--approval-mode", "plan", "--skip-trust"]
        model = config.active_model()
        if model:
            cmd.extend(["-m", model])
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=config.timeout_seconds,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or f"gemini exited with {proc.returncode}")
        return proc.stdout.strip()
    finally:
        try:
            os.remove(img_path)
        except OSError:
            pass


def _call_codex_cli(
    user_request: str,
    screen: ScreenState,
    history: list[str],
    config: Config,
    session_history: list[str] | None = None,
) -> str:
    codex_bin = shutil.which("codex.cmd") or shutil.which("codex")
    if not codex_bin:
        raise RuntimeError(
            "`codex` CLI not found on PATH. Install Codex CLI (`npm i -g @openai/codex`) and run `codex login` with your ChatGPT subscription."
        )

    img_path = screen.save_temp_png()
    try:
        prompt = f"{SYSTEM_PROMPT}\n\n" + _build_user_prompt(user_request, screen, history, session_history=session_history)
        cmd = [codex_bin, "exec", "--sandbox", "read-only", "-i", img_path]
        model = config.active_model()
        if model and model != "default":
            cmd.extend(["-m", model])
        cmd.append(prompt)
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=config.timeout_seconds,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or f"codex exited with {proc.returncode}")
        return proc.stdout.strip()
    finally:
        try:
            os.remove(img_path)
        except OSError:
            pass


def _call_ollama_api(
    user_request: str,
    screen: ScreenState,
    history: list[str],
    config: Config,
    session_history: list[str] | None = None,
) -> str:
    """Call local Ollama /api/chat with screenshot + UI tree (100% local, zero cloud data)."""
    base_url = resolve_ollama_url(config)
    model = config.active_model()
    if not model:
        detected = list_ollama_models(config)
        if not detected:
            raise RuntimeError(
                f"No Ollama models detected at {base_url}. Start Ollama and pull a vision model (e.g. `ollama pull qwen2.5vl:7b`)."
            )
        model = detected[0]

    prompt = _build_user_prompt(user_request, screen, history, session_history=session_history)
    body = {
        "model": model,
        "stream": False,
        "think": False,
        "options": {"temperature": 0.1, "num_predict": 256},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": prompt,
                "images": [screen.to_base64()],
            },
        ],
    }
    req = urllib.request.Request(
        f"{base_url}/api/chat",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=max(config.timeout_seconds, 60)) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"Ollama HTTP {exc.code} at {base_url}: {detail}") from None
    except Exception as exc:
        raise RuntimeError(f"Cannot reach Ollama at {base_url}: {exc}") from None

    msg = data.get("message") or {}
    return str(msg.get("content", "")).strip()


def _call_anthropic_api(
    user_request: str,
    screen: ScreenState,
    history: list[str],
    config: Config,
    api_key: str,
    session_history: list[str] | None = None,
) -> str:
    """Call Anthropic Messages API directly with screenshot + UI tree."""
    alias_map = {
        "sonnet": "claude-sonnet-4-5",
        "haiku": "claude-haiku-4-5",
        "opus": "claude-opus-4-5",
    }
    raw_model = config.active_model() or "sonnet"
    model = alias_map.get(raw_model, raw_model)
    prompt = _build_user_prompt(user_request, screen, history, session_history=session_history)
    body = {
        "model": model,
        "max_tokens": 256,
        "system": SYSTEM_PROMPT,
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": screen.mime_type,
                            "data": screen.to_base64(),
                        },
                    },
                    {"type": "text", "text": prompt},
                ],
            }
        ],
    }
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=config.timeout_seconds) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300].replace(api_key, "***")
        raise RuntimeError(f"Anthropic API HTTP {exc.code}: {detail}") from None
    except Exception as exc:
        raise RuntimeError(f"Anthropic API request failed: {exc}") from None

    blocks = data.get("content") or []
    return "\n".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text").strip()


_OPENAI_EFFORT_CACHE: dict[str, str | None] = {}


def _call_openai_api(
    user_request: str,
    screen: ScreenState,
    history: list[str],
    config: Config,
    api_key: str,
    session_history: list[str] | None = None,
) -> str:
    """Call OpenAI Chat Completions API with minimal reasoning effort for fast desktop control."""
    raw_model = config.active_model()
    model = "gpt-6.1-terra" if not raw_model or raw_model == "default" else raw_model
    prompt = _build_user_prompt(user_request, screen, history, session_history=session_history)
    base_messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": [
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{screen.mime_type};base64,{screen.to_base64()}"},
                },
                {"type": "text", "text": prompt},
            ],
        },
    ]

    # Try lowest possible reasoning effort first ("none" -> "minimal" -> "low" -> omit), cached per model
    if model in _OPENAI_EFFORT_CACHE:
        effort_attempts: list[str | None] = [_OPENAI_EFFORT_CACHE[model]]
    else:
        effort_attempts = ["none", "minimal", "low", None]
    data = None
    last_err = ""
    for effort in effort_attempts:
        body: dict = {
            "model": model,
            "messages": base_messages,
            "max_completion_tokens": 256,
        }
        if effort is not None:
            body["reasoning_effort"] = effort
        req = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=config.timeout_seconds) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                _OPENAI_EFFORT_CACHE[model] = effort
                break
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300].replace(api_key, "***")
            last_err = f"OpenAI API HTTP {exc.code}: {detail}"
            if exc.code == 400 and ("reasoning_effort" in detail.lower() or "unsupported" in detail.lower()):
                continue
            raise RuntimeError(last_err) from None
        except Exception as exc:
            raise RuntimeError(f"OpenAI API request failed: {exc}") from None

    if data is None:
        raise RuntimeError(last_err or "OpenAI API request failed.")

    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("OpenAI API returned no choices.")
    return str((choices[0].get("message") or {}).get("content", "")).strip()


def plan_next_actions(
    user_request: str,
    screen: ScreenState,
    history: list[str],
    config: Config,
    session_history: list[str] | None = None,
) -> tuple[list[Action], str]:
    """Ask the configured backend for the next action(s)."""
    backend = config.backend.lower()
    if backend == "claude":
        api_key = resolve_anthropic_api_key(config)
        if config.claude_auth == "api_key" and api_key:
            raw = _call_anthropic_api(user_request, screen, history, config, api_key, session_history=session_history)
        elif shutil.which("claude.cmd") or shutil.which("claude"):
            prompt = _build_user_prompt(user_request, screen, history, session_history=session_history)
            try:
                raw = _call_claude_stream_json(prompt, screen, config)
            except Exception:
                raw = _call_claude_read_fallback(user_request, screen, history, config, session_history=session_history)
        elif api_key:
            raw = _call_anthropic_api(user_request, screen, history, config, api_key, session_history=session_history)
        else:
            raise RuntimeError("No Claude Code CLI or ANTHROPIC_API_KEY configured. Open Setup (?) to configure Claude.")
    elif backend == "gemini":
        api_key = resolve_gemini_api_key(config)
        if config.gemini_auth == "cli" and (shutil.which("gemini.cmd") or shutil.which("gemini")):
            raw = _call_gemini_cli(user_request, screen, history, config, session_history=session_history)
        elif api_key:
            raw = _call_gemini_api(user_request, screen, history, config, api_key, session_history=session_history)
        elif shutil.which("gemini.cmd") or shutil.which("gemini"):
            raw = _call_gemini_cli(user_request, screen, history, config, session_history=session_history)
        else:
            raise RuntimeError("No GEMINI_API_KEY configured. Open Setup (?) to paste your key, or switch backends.")
    elif backend in ("openai", "codex", "chatgpt"):
        api_key = resolve_openai_api_key(config)
        if config.openai_auth == "api_key" and api_key:
            raw = _call_openai_api(user_request, screen, history, config, api_key, session_history=session_history)
        elif shutil.which("codex.cmd") or shutil.which("codex"):
            raw = _call_codex_cli(user_request, screen, history, config, session_history=session_history)
        elif api_key:
            raw = _call_openai_api(user_request, screen, history, config, api_key, session_history=session_history)
        else:
            raise RuntimeError(
                "No Codex CLI (ChatGPT subscription) or OPENAI_API_KEY configured. Open Setup (?) to sign in or paste an API key."
            )
    elif backend == "ollama":
        raw = _call_ollama_api(user_request, screen, history, config, session_history=session_history)
    else:
        raise ValueError(f"Unsupported backend: {config.backend}")

    return parse_plan(raw), raw


def run_agent_task(
    user_request: str,
    config: Config,
    *,
    stop_signal: StopSignal | None = None,
    log: Callable[[str], None] = print,
    confirm_fn=None,
    session_history: list[str] | None = None,
) -> list[str]:
    """Run the multi-step observe -> plan -> execute loop for one voice request, maintaining session memory."""
    history: list[str] = []
    completed = False
    consecutive_waits = 0
    last_click_raw = ""
    repeat_clicks = 0

    for step in range(1, config.max_steps + 1):
        if stop_signal and stop_signal.is_stopped:
            log("[yellow]Stopped by user.[/yellow]")
            break

        log(f"[dim]Step {step}/{config.max_steps}: capturing screen & UI tree...[/dim]")
        screen = capture_screen(max_width=config.screenshot_max_width)

        # Inject anti-stuck nudges if the model is looping on wait or repeating the exact same click
        effective_request = user_request
        if consecutive_waits >= 1:
            effective_request += " [SYSTEM: Do NOT emit 'wait' alone again. Take a concrete click/type/press/open action now, or emit done.]"
        if repeat_clicks >= 2:
            effective_request += f" [SYSTEM: Your previous `{last_click_raw}` did not work. Do NOT repeat it — try a different coordinate, element, or shortcut.]"

        log(f"[cyan]Planning via {config.backend} ({config.active_model() or 'default'})...[/cyan]")
        actions, raw = plan_next_actions(
            effective_request, screen, history, config, session_history=session_history
        )

        if stop_signal and stop_signal.is_stopped:
            log("[yellow]Interrupted by newer instruction.[/yellow]")
            break

        if not actions:
            log(f"[yellow]No actionable commands parsed. Raw reply:[/yellow] {raw[:300]}")
            break

        # A pure `say` reply (no acting commands) answers the user's question and completes the turn
        if all(a.kind == "say" for a in actions):
            for action in actions:
                _, status = execute_action(
                    action,
                    screen,
                    dry_run=config.dry_run,
                    confirm_risky=config.confirm_risky,
                    speak_replies=config.speak_replies,
                    stop_signal=stop_signal,
                    confirm_fn=confirm_fn,
                )
                log(f"  [green]>[/green] {action.raw}  [dim]-> {status}[/dim]")
                history.append(f"{action.raw} => {status}")
            completed = True
            break

        # Track wait-only turns and repeated identical clicks
        if all(a.kind == "wait" for a in actions):
            consecutive_waits += 1
            if consecutive_waits >= 2:
                log("[yellow]Skipped repeated wait-only turn.[/yellow]")
                history.append("wait skipped (already waited)")
                continue
        else:
            consecutive_waits = 0

        if len(actions) == 1 and actions[0].kind == "click":
            if actions[0].raw == last_click_raw:
                repeat_clicks += 1
            else:
                last_click_raw = actions[0].raw
                repeat_clicks = 1
        else:
            last_click_raw = ""
            repeat_clicks = 0

        finished = False
        for action in actions:
            keep_going, status = execute_action(
                action,
                screen,
                dry_run=config.dry_run,
                confirm_risky=config.confirm_risky,
                speak_replies=config.speak_replies,
                stop_signal=stop_signal,
                confirm_fn=confirm_fn,
            )
            log(f"  [green]>[/green] {action.raw}  [dim]-> {status}[/dim]")
            history.append(f"{action.raw} => {status}")
            if not keep_going:
                finished = True
                if action.kind == "done":
                    completed = True
                break

        if finished or config.dry_run:
            break

    if not completed and not (stop_signal and stop_signal.is_stopped) and not config.dry_run:
        log(f"[yellow]Reached {config.max_steps} steps — say 'continue' to keep going.[/yellow]")

    # Record a compact summary into persistent session history so follow-up voice turns have full context
    if session_history is not None:
        outcome = "done" if completed else ("interrupted" if (stop_signal and stop_signal.is_stopped) else "incomplete")
        steps_summary = "; ".join(history[-6:]) if history else "no actions"
        session_history.append(f'Turn: "{user_request}" [{outcome}] -> {steps_summary}')
        if len(session_history) > 12:
            del session_history[:-12]

    return history

