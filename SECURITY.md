# Security Policy

## Local Data & Privacy

- **Microphone audio:** Transcribed locally on your machine using `faster-whisper`. Raw audio is never uploaded.
- **API keys:** Any API keys you enter in Bungee Setup are stored locally on your machine at `%LOCALAPPDATA%\Bungee\state.json` and are never written to logs or sent anywhere except the provider you selected.
- **Screen capture:** When a cloud provider (Gemini, Claude, or OpenAI) is selected, downscaled screenshots and foreground UI Automation element labels (never password field values) are sent to that provider to plan actions. Use **Ollama** for 100% local, offline operation.
- **Safety gate:** Bungee prompts for confirmation before clicking risky/destructive labels (Send, Delete, Pay, Submit, etc.), interacting with password fields, pressing system shortcuts (`Alt+F4`), or opening shell tools. Press **`Esc` twice** at any time to stop everything.

## Reporting a Vulnerability

Please do **not** open a public GitHub issue for security vulnerabilities. Instead, use GitHub's **Private Vulnerability Reporting** (Security tab → Report a vulnerability) or contact the repository maintainer directly.
