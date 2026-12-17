<p align="center">
  <img src="assets/bungee-banner.png" alt="BUNGEE — Talk. Click. Done. Voice-Controlled Windows Agent for Gemini & Claude" width="100%">
</p>

<p align="center">
  <img src="assets/bungee-logo.png" alt="BUNGEE logo" width="84">
</p>

<h1 align="center">BUNGEE</h1>

<p align="center">
  <b>Talk. Click. Done.</b><br>
  Voice-controlled Windows desktop agent powered by <b>local offline Whisper</b> and your existing <b>Gemini</b> or <b>Claude</b> subscription — <b>zero API keys required</b>.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011-0F2942?style=for-the-badge&logo=windows&logoColor=white" alt="Windows">
  <img src="https://img.shields.io/badge/Python-3.11%2B-0E7490?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/Backends-Gemini%20%7C%20Claude-6D4C7D?style=for-the-badge" alt="Gemini and Claude">
  <img src="https://img.shields.io/badge/License-MIT-15803D?style=for-the-badge" alt="MIT License">
</p>

---

## Why BUNGEE?

- **Subscription-powered (no API keys):** Runs through your signed-in **Gemini CLI** or **Claude Code** CLI — switch between **Gemini** and **Claude** live with a single click or voice command (`"switch to gemini"` / `"switch to claude"`).
- **Floating Windows Overlay UI:** Always-on-top compact dark HUD with live status indicator, backend toggle pills, **Live / Dry-run** mode switch, push-to-talk button, quick command input, and native safety confirmation dialogs.
- **Offline Local Voice:** Push-to-talk (`Ctrl+Space` or `Right Alt`) transcribed locally on CPU with `faster-whisper` (~0.5s). Your raw microphone audio never leaves your PC.
- **Instant Local Commands (<50ms):** Deterministic commands (`scroll down`, `next tab`, `open chrome`, `zoom in`, `type hello`, `mute`, `copy`, `paste`) execute immediately without calling any model.
- **DPI-Aware Windows UI Automation:** Captures downscaled screenshots plus numbered interactive UI elements (`#1`, `#2`, ...) from the active Windows app for pixel-accurate clicking and typing.
- **Built-in Safety Gate:** Asks for confirmation before risky actions (clicking Delete/Send/Pay/Submit, typing into password fields, `Alt+F4`, or opening shell tools). Press **`Esc` twice** anytime for an instant emergency stop.

## How it works

```mermaid
flowchart LR
    V["Voice (Ctrl+Space)<br/>Local faster-whisper"] --> I{"Instant command?"}
    I -->|Yes, <50ms| G["Safety Gate<br/>(confirm risky / Esc x2)"]
    I -->|No| C["Screen + Windows<br/>UI Automation Tree"]
    C --> P["Subscription Planner<br/>Gemini CLI / Claude Code"]
    P --> G
    G --> E["Windows Executor<br/>click, type, press, open"]
```

## Quick Start

### 1. Sign into Gemini and/or Claude once
```powershell
# Gemini subscription (choose "Login with Google")
gemini

# Claude subscription
claude auth login
```

### 2. Launch the Floating UI
Double-click **`Launch-Bungee.cmd`** in the project folder, or run:
```powershell
cd "$env:USERPROFILE\OneDrive\Desktop\bungee"
.\.venv\Scripts\bungee-ui.exe
```

### 3. Or run in the terminal
```powershell
# Check microphone, screen capture, UI tree, and CLIs
.\.venv\Scripts\bungee.exe doctor

# Start in safe dry-run mode (plans without clicking)
.\.venv\Scripts\bungee.exe --dry-run

# Start live with Gemini (or --backend claude)
.\.venv\Scripts\bungee.exe --backend gemini
```

## Live Controls

| Action | Voice | UI / Terminal |
|---|---|---|
| Talk | Hold `Ctrl+Space` (or `--hotkey right_alt`) | Hold **Hold to Talk** button |
| Switch to Gemini | `"switch to gemini"` / `"use gemini"` | Click **Gemini** pill or type `/gemini` |
| Switch to Claude | `"switch to claude"` / `"use claude"` | Click **Claude** pill or type `/claude` |
| Toggle Dry-run / Live | `"dry run mode"` / `"live mode"` | Click **LIVE / DRY-RUN** pill or type `/dry-run`, `/live` |
| Emergency Stop | Press `Esc` twice | Click **Stop** button |

## Useful Options

```powershell
# Use Right Alt instead of Ctrl+Space for push-to-talk
.\.venv\Scripts\bungee-ui.exe --hotkey right_alt

# Enable spoken replies via built-in Windows TTS
.\.venv\Scripts\bungee-ui.exe --speak

# Use Claude Haiku for faster responses
.\.venv\Scripts\bungee.exe --backend claude --model haiku

# One-shot text command
.\.venv\Scripts\bungee.exe run "open notepad and type hello from bungee"
```

## Project Structure

```text
bungee/
├── assets/
│   ├── bungee-banner.png         # GitHub hero banner
│   ├── bungee-logo.png           # App icon (PNG)
│   └── bungee-logo.ico           # Windows multi-size icon
├── design/
│   ├── bungee-refract-brand-board.html  # Refract Daylight branded UI system & prototype
│   ├── bungee-design-board-v2.html      # 3-direction UI comparison board
│   └── bungee-design-board.html         # Initial concept board
├── src/bungee/
│   ├── actions.py                # One-line action grammar parser
│   ├── capture.py                # DPI-aware screen capture + Windows UI Automation tree
│   ├── cli.py                    # Terminal CLI & live backend switcher
│   ├── config.py                 # Runtime config & per-backend model defaults
│   ├── executor.py               # Windows mouse/keyboard/app executor + TTS
│   ├── instant.py                # <50ms deterministic local voice commands
│   ├── planner.py                # Subscription CLI planners (Gemini / Claude / Codex)
│   ├── safety.py                 # Risk classification & Esc x2 emergency stop
│   ├── ui.py                     # Floating always-on-top Windows overlay HUD
│   └── voice.py                  # Push-to-talk recorder + local faster-whisper STT
├── tests/
│   └── test_bungee.py            # Unit tests
├── Launch-Bungee.cmd             # One-click Windows UI launcher
├── pyproject.toml
├── LICENSE
└── README.md
```

## Windows Installer & First-Run Setup

Build the standalone `Bungee.exe` and the per-user Windows installer (`Bungee-Setup-0.1.0.exe`, no admin required):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
```

On first launch, **Bungee** automatically opens a 3-step Refract setup walkthrough that checks your microphone & display, lets you sign into **Gemini** or **Claude** with one click, and starts you in safe **Dry-run** mode. You can re-open the walkthrough anytime via Start Menu → **Bungee Setup Walkthrough** or `bungee-ui --setup`.

## Development & Tests

```powershell
.\.venv\Scripts\pytest.exe tests -v
```

## License

MIT — see [LICENSE](LICENSE).
