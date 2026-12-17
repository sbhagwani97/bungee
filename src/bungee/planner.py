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

SYSTEM_PROMPT = """You are BUNGEE, a fast, precise Windows desktop control planner.
You see the user's current screen image and a list of numbered UI Automation elements (#1, #2, ...) from the active window.
Output ONLY action lines, one command per line. Do NOT output markdown fences, explanations, or prose outside commands.

Available commands:
- click #N                     (preferred when a matching UI element #N exists)
- click X Y [left|right|middle] (image pixel coordinates when no #N matches)
- double #N  |  double X Y
- rightclick #N  |  rightclick X Y
- move X Y
- drag X1 Y1 X2 Y2
- scroll [X Y] up|down|left|right [AMOUNT]
- type #N "text"               (click element #N then type text)
- type "text"                  (type at current focus)
- press KEY[+KEY]              (e.g. press enter, press ctrl+l, press alt+tab, press win)
- open "app or url"            (e.g. open "chrome", open "notepad", open "https://youtube.com")
- wait MS                      (e.g. wait 800 after opening an app or loading a page)
- say "short spoken answer"    (use for questions or brief status updates)
- done "short summary"         (emit when the user's goal is complete)

Rules:
1. Prefer `click #N` or `type #N "text"` over raw X Y coordinates whenever the element is listed.
2. When using X Y coordinates, use the pixel coordinates of the provided screenshot image (width x height given in the prompt).
3. You may emit 1-4 actions per turn (e.g., `open "notepad"`, `wait 800`, then let the next turn inspect the new screen).
4. If the screen needs to update before you can see the next element (e.g., after clicking a menu or opening an app), end the turn WITHOUT `done` so you get a fresh screenshot.
5. Emit `done "summary"` as soon as the task is finished or if you just answered a question with `say`.
"""


def _build_user_prompt(
    user_request: str,
    screen: ScreenState,
    history: list[str],
    screenshot_path: str | None = None,
) -> str:
    hist_block = "\n".join(f"- {h}" for h in history[-12:]) if history else "(none yet)"
    path_note = f"\nScreenshot file path (inspect with Read tool): {screenshot_path}\n" if screenshot_path else ""
    return (
        f"User voice request: {user_request}\n"
        f"Active window: {screen.active_window or '(unknown)'}\n"
        f"Screenshot image size: {screen.image_width}x{screen.image_height}\n"
        f"{path_note}"
        f"Actions already taken this request:\n{hist_block}\n\n"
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
                        "media_type": "image/png",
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


def _call_claude_read_fallback(user_request: str, screen: ScreenState, history: list[str], config: Config) -> str:
    """Fallback: save temp PNG and allow Claude Code only the Read tool to inspect it."""
    claude_bin = shutil.which("claude")
    if not claude_bin:
        raise RuntimeError("`claude` CLI not found on PATH.")

    img_path = screen.save_temp_png()
    try:
        prompt = _build_user_prompt(user_request, screen, history, screenshot_path=img_path)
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


def list_available_models(backend: str, config: Config) -> list[str]:
    """Return latest usable vision/planning models for the chosen backend (live-fetched for Gemini)."""
    if backend == "claude":
        return list(_DEFAULT_CLAUDE_MODELS)
    if backend != "gemini":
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


def resolve_gemini_api_key(config: Config) -> str | None:
    """Resolve Gemini API key from Config, environment, or local saved state."""
    if config.gemini_api_key and config.gemini_api_key.strip():
        return config.gemini_api_key.strip()
    for env_name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY"):
        val = os.environ.get(env_name, "").strip()
        if val:
            return val
    try:
        from .ui import load_saved_state

        saved = str(load_saved_state().get("gemini_api_key", "")).strip()
        if saved:
            return saved
    except Exception:
        pass
    return None


def _call_gemini_api(user_request: str, screen: ScreenState, history: list[str], config: Config, api_key: str) -> str:
    """Call Google Gemini REST API directly with screenshot + UI tree (fast, works with free-tier key)."""
    model = config.active_model() or "gemini-3.5-flash-lite"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    prompt = _build_user_prompt(user_request, screen, history)
    body = {
        "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"inline_data": {"mime_type": "image/png", "data": screen.to_base64()}},
                    {"text": prompt},
                ],
            }
        ],
        "generationConfig": {"temperature": 0.1},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=config.timeout_seconds) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        # Never echo keys in error text
        detail = detail.replace(api_key, "***")
        raise RuntimeError(f"Gemini API HTTP {exc.code}: {detail}") from None
    except Exception as exc:
        raise RuntimeError(f"Gemini API request failed: {exc}") from None

    candidates = data.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Gemini API returned no candidates: {str(data)[:200]}")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    return "\n".join(str(p.get("text", "")) for p in parts if p.get("text")).strip()


def _call_gemini_cli(user_request: str, screen: ScreenState, history: list[str], config: Config) -> str:
    gemini_bin = shutil.which("gemini.cmd") or shutil.which("gemini")
    if not gemini_bin:
        raise RuntimeError("`gemini` CLI not found on PATH. Install @google/gemini-cli and sign in with your Google account.")

    img_path = screen.save_temp_png()
    try:
        # Gemini CLI supports @<filepath> to attach images/files directly in the prompt
        prompt = (
            f"@{img_path}\n\n"
            f"{SYSTEM_PROMPT}\n\n"
            + _build_user_prompt(user_request, screen, history)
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


def _call_codex_cli(user_request: str, screen: ScreenState, history: list[str], config: Config) -> str:
    codex_bin = shutil.which("codex.cmd") or shutil.which("codex")
    if not codex_bin:
        raise RuntimeError("`codex` CLI not found on PATH. Install Codex CLI and run `codex login`.")

    img_path = screen.save_temp_png()
    try:
        prompt = f"{SYSTEM_PROMPT}\n\n" + _build_user_prompt(user_request, screen, history)
        cmd = [codex_bin, "exec", "--sandbox", "read-only", "-i", img_path]
        model = config.active_model()
        if model:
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


def plan_next_actions(
    user_request: str,
    screen: ScreenState,
    history: list[str],
    config: Config,
) -> tuple[list[Action], str]:
    """Ask the configured subscription CLI for the next action(s)."""
    backend = config.backend.lower()
    if backend == "claude":
        prompt = _build_user_prompt(user_request, screen, history)
        try:
            raw = _call_claude_stream_json(prompt, screen, config)
        except Exception:
            raw = _call_claude_read_fallback(user_request, screen, history, config)
    elif backend == "gemini":
        api_key = resolve_gemini_api_key(config)
        if api_key:
            raw = _call_gemini_api(user_request, screen, history, config, api_key)
        elif shutil.which("gemini.cmd") or shutil.which("gemini"):
            raw = _call_gemini_cli(user_request, screen, history, config)
        else:
            raise RuntimeError(
                "No GEMINI_API_KEY configured. Open Bungee Setup (--setup) to paste your free-tier key, or switch to Claude."
            )
    elif backend == "codex":
        raw = _call_codex_cli(user_request, screen, history, config)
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
) -> list[str]:
    """Run the multi-step observe -> plan -> execute loop for one voice request."""
    history: list[str] = []

    for step in range(1, config.max_steps + 1):
        if stop_signal and stop_signal.is_stopped:
            log("[yellow]Stopped by user (Esc).[/yellow]")
            break

        log(f"[dim]Step {step}/{config.max_steps}: capturing screen & UI tree...[/dim]")
        screen = capture_screen(max_width=config.screenshot_max_width)

        log(f"[cyan]Planning via {config.backend} ({config.active_model() or 'default'})...[/cyan]")
        actions, raw = plan_next_actions(user_request, screen, history, config)

        if not actions:
            log(f"[yellow]No actionable commands parsed. Raw reply:[/yellow] {raw[:300]}")
            break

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
                break

        if finished or config.dry_run:
            break

    return history

