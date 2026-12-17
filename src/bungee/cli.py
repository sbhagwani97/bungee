from __future__ import annotations

import argparse
import re
import shutil
import threading
import time

from rich.console import Console
from rich.panel import Panel
import sounddevice as sd

from .capture import capture_screen
from .config import Config
from .executor import execute_action, speak_windows
from .instant import match_instant_command
from .planner import run_agent_task
from .safety import StopSignal
from .voice import HotkeyController, LocalTranscriber, PushToTalkRecorder

console = Console()

_SWITCH_RE = re.compile(
    r"^(?:/|switch(?:\s+backend)?\s+to\s+|use\s+)(claude|gemini|openai|codex|chatgpt|ollama)(?:\s+([a-z0-9._:-]+))?\.?$",
    re.I,
)


def try_handle_meta_command(text: str, config: Config) -> bool:
    """Handle live backend/mode switching via voice or typed slash commands."""
    raw = text.strip()
    low = raw.lower().rstrip(".!?")

    m = _SWITCH_RE.match(low)
    if m:
        new_backend = m.group(1).lower()
        if new_backend in ("codex", "chatgpt"):
            new_backend = "openai"
        new_model = m.group(2) if m.group(2) else None
        config.switch_backend(new_backend, model=new_model)
        msg = f"Switched to {config.backend} ({config.active_model() or 'default'})"
        console.print(f"[bold cyan]{msg}[/bold cyan]")
        if config.speak_replies:
            speak_windows(f"Switched to {config.backend}")
        return True

    if low in ("/status", "status"):
        console.print(
            f"[cyan]Backend:[/cyan] {config.backend} ({config.active_model() or 'default'})  |  "
            f"[cyan]Mode:[/cyan] {'dry-run' if config.dry_run else 'live'}"
        )
        return True

    if low in ("/dry-run", "/dryrun", "dry run mode"):
        config.dry_run = True
        console.print("[yellow]Switched to DRY-RUN mode (no clicking or typing).[/yellow]")
        return True

    if low in ("/live", "live mode"):
        config.dry_run = False
        console.print("[green]Switched to LIVE mode (clicks & types enabled).[/green]")
        return True

    return False


def _handle_command_text(text: str, config: Config, stop_signal: StopSignal) -> None:
    if try_handle_meta_command(text, config):
        return

    stop_signal.reset()
    t0 = time.perf_counter()

    instant = match_instant_command(text)
    if instant is not None:
        console.print(f"[bold magenta]Instant:[/bold magenta] {text}")
        for act in instant:
            _, status = execute_action(
                act,
                None,
                dry_run=config.dry_run,
                confirm_risky=config.confirm_risky,
                speak_replies=config.speak_replies,
                stop_signal=stop_signal,
            )
            ms = int((time.perf_counter() - t0) * 1000)
            console.print(f"  [green]>[/green] {act.raw} [dim]-> {status} ({ms} ms)[/dim]")
        return

    console.print(f"[bold blue]Task:[/bold blue] {text}")
    try:
        run_agent_task(
            text,
            config,
            stop_signal=stop_signal,
            log=lambda msg: console.print(msg),
        )
    except Exception as exc:
        console.print(f"[bold red]Planner error:[/bold red] {exc}")


def cmd_doctor(config: Config) -> int:
    console.print(Panel.fit("BUNGEE System Check", style="bold cyan"))
    ok = True

    # 1. Backends (API keys, Subscription CLIs, Local Ollama)
    from .planner import (
        list_ollama_models,
        resolve_anthropic_api_key,
        resolve_gemini_api_key,
        resolve_ollama_url,
        resolve_openai_api_key,
    )

    gem_key = resolve_gemini_api_key(config)
    ant_key = resolve_anthropic_api_key(config)
    oai_key = resolve_openai_api_key(config)
    oll_models = list_ollama_models(config)
    console.print(f"Gemini API key: {'[green]OK[/green]' if gem_key else '[dim]not set[/dim]'}")
    console.print(f"Anthropic API key: {'[green]OK[/green]' if ant_key else '[dim]not set[/dim]'}")
    console.print(f"OpenAI API key: {'[green]OK[/green]' if oai_key else '[dim]not set[/dim]'}")
    console.print(
        f"Ollama ({resolve_ollama_url(config)}): "
        + (f"[green]OK[/green] ({len(oll_models)} models: {', '.join(oll_models[:4])})" if oll_models else "[dim]not reachable[/dim]")
    )
    for name in ("claude", "gemini", "codex"):
        path = shutil.which(f"{name}.cmd") or shutil.which(name)
        marker = "[green]OK[/green]" if path else "[dim]not found[/dim]"
        console.print(f"CLI `{name}`: {marker}" + (f" ({path})" if path else ""))

    # 2. Microphone
    try:
        default_in = sd.query_devices(kind="input")
        console.print(f"Microphone: [green]OK[/green] ({default_in['name']})")
    except Exception as exc:
        console.print(f"Microphone: [red]FAIL[/red] ({exc})")
        ok = False

    # 3. Screen capture + UI Automation
    try:
        screen = capture_screen(max_width=config.screenshot_max_width)
        console.print(
            f"Screen capture: [green]OK[/green] "
            f"({screen.screen_width}x{screen.screen_height} -> {screen.image_width}x{screen.image_height}, "
            f"active=\"{screen.active_window}\", uia_elements={len(screen.elements)})"
        )
    except Exception as exc:
        console.print(f"Screen capture: [red]FAIL[/red] ({exc})")
        ok = False

    return 0 if ok else 1


def cmd_listen(config: Config) -> int:
    recorder = PushToTalkRecorder()
    transcriber = LocalTranscriber(model_size=config.whisper_model, language=config.language)
    stop_signal = StopSignal()
    busy_lock = threading.Lock()

    console.print(
        Panel.fit(
            f"[bold]BUNGEE ready[/bold]\n"
            f"Backend: [cyan]{config.backend}[/cyan] (model: {config.active_model() or 'default'})\n"
            f"Mode: {'[yellow]DRY-RUN[/yellow]' if config.dry_run else '[green]LIVE (clicks & types)[/green]'}\n"
            f"Push-to-talk: hold [bold]{config.hotkey.upper()}[/bold], speak, then release\n"
            f"Switch live: say [bold]\"switch to gemini\"[/bold] / [bold]\"switch to claude\"[/bold] or type [bold]/gemini[/bold], [bold]/claude[/bold], [bold]/status[/bold]\n"
            f"Emergency stop: press [bold]Esc twice[/bold]  |  Type `quit` to exit",
            title="BUNGEE",
            border_style="cyan",
        )
    )

    console.print(f"[dim]Loading local Whisper model `{config.whisper_model}` (downloads once on first run)...[/dim]")
    transcriber.load()
    console.print("[green]Local Whisper ready.[/green]\n")

    def on_ptt_start() -> None:
        if recorder.start():
            console.print("[bold yellow]â— Listening...[/bold yellow]")

    def on_ptt_stop() -> None:
        audio = recorder.stop()
        if audio.size == 0:
            return

        def _worker() -> None:
            t0 = time.perf_counter()
            transcript = transcriber.transcribe(audio)
            stt_ms = int((time.perf_counter() - t0) * 1000)
            if not transcript:
                console.print("[dim](no speech detected)[/dim]")
                return
            console.print(f"[bold green]Heard ({stt_ms} ms):[/bold green] {transcript}")
            with busy_lock:
                _handle_command_text(transcript, config, stop_signal)

        threading.Thread(target=_worker, daemon=True).start()

    def on_emergency_stop() -> None:
        stop_signal.trigger()
        console.print("[bold red]â–  Emergency stop triggered (Esc x2)[/bold red]")

    hotkeys = HotkeyController(
        config.hotkey,
        on_ptt_start=on_ptt_start,
        on_ptt_stop=on_ptt_stop,
        on_emergency_stop=on_emergency_stop,
    )
    hotkeys.start()

    try:
        while True:
            typed = input().strip()
            if not typed:
                continue
            if typed.lower() in ("quit", "exit", "q"):
                break
            with busy_lock:
                _handle_command_text(typed, config, stop_signal)
    except (KeyboardInterrupt, EOFError):
        pass
    finally:
        hotkeys.stop()
        console.print("[dim]BUNGEE stopped.[/dim]")

    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="bungee",
        description="Voice-controlled Windows desktop agent powered by local Whisper + subscription CLIs.",
    )
    p.add_argument("--backend", choices=["claude", "gemini", "openai", "codex", "ollama"], default="gemini", help="Planner backend")
    p.add_argument("--model", default="", help="Optional model override for the active backend")
    p.add_argument("--ollama-url", default="http://127.0.0.1:11434", help="Local Ollama server URL")
    p.add_argument("--whisper-model", default="base.en", help="Local faster-whisper model (tiny.en, base.en, base, small)")
    p.add_argument("--language", default="en", help="Spoken language ISO code, or 'auto'")
    p.add_argument("--hotkey", choices=["ctrl+space", "right_alt"], default="ctrl+space", help="Push-to-talk hotkey")
    p.add_argument("--dry-run", action="store_true", help="Plan and print actions without clicking or typing")
    p.add_argument("--theme", choices=["daylight", "twilight"], default="daylight", help="Overlay UI theme (for `bungee ui`)")
    p.add_argument("--no-confirm", action="store_true", help="Disable safety confirmation prompts (not recommended)")
    p.add_argument("--speak", action="store_true", help="Speak replies aloud via Windows TTS")
    p.add_argument("--max-steps", type=int, default=5, help="Max observe->plan->act turns per request")

    sub = p.add_subparsers(dest="command")
    sub.add_parser("ui", help="Launch the floating BUNGEE desktop overlay UI")
    sub.add_parser("doctor", help="Check microphone, screen capture, UI Automation, and subscription CLIs")

    run_p = sub.add_parser("run", help="Run a single text command immediately")
    run_p.add_argument("text", nargs="+", help="Command to run")

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    config = Config(
        backend="openai" if args.backend == "codex" else args.backend,
        model=None if args.model in ("", "default", "none") else args.model,
        ollama_url=args.ollama_url,
        whisper_model=args.whisper_model,
        language=None if args.language == "auto" else args.language,
        hotkey=args.hotkey,
        dry_run=args.dry_run,
        confirm_risky=not args.no_confirm,
        speak_replies=args.speak,
        max_steps=args.max_steps,
    )

    if args.command == "ui":
        from .ui import launch_ui

        return launch_ui(config, theme=args.theme)

    if args.command == "doctor":
        return cmd_doctor(config)

    if args.command == "run":
        stop_signal = StopSignal()
        _handle_command_text(" ".join(args.text), config, stop_signal)
        return 0

    return cmd_listen(config)


if __name__ == "__main__":
    raise SystemExit(main())

