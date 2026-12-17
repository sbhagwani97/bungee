from __future__ import annotations

import re
import threading

from .actions import Action
from .capture import ScreenState

_RISKY_LABEL_RE = re.compile(
    r"\b(send|delete|remove|trash|erase|format|uninstall|pay|purchase|buy|checkout|transfer|submit|confirm|wipe|shutdown|restart|sign out|log out)\b",
    re.I,
)

_RISKY_HOTKEYS = {
    "alt+f4",
    "ctrl+shift+del",
    "ctrl+shift+delete",
    "win+l",
    "ctrl+alt+del",
    "ctrl+alt+delete",
}

_RISKY_OPEN_RE = re.compile(r"(cmd|powershell|pwsh|regedit|diskpart|format|del\b|rm\b)", re.I)


class StopSignal:
    """Thread-safe emergency stop flag triggered by double-Esc."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def trigger(self) -> None:
        self._event.set()

    def reset(self) -> None:
        self._event.clear()

    @property
    def is_stopped(self) -> bool:
        return self._event.is_set()


def assess_risk(action: Action, screen: ScreenState | None) -> str | None:
    """Return a human-readable risk reason if confirmation is required, else None."""
    if action.kind in ("click", "double", "rightclick", "type") and "element" in action.args and screen:
        ref = action.args["element"]
        el = next((e for e in screen.elements if e.ref == ref), None)
        if el:
            if el.is_password:
                return f'Interacting with password field #{el.ref} ("{el.name}")'
            if action.kind != "type" and _RISKY_LABEL_RE.search(el.name):
                return f'Clicking potentially destructive/external action #{el.ref} ("{el.name}")'

    if action.kind == "press":
        keys = action.args.get("keys", "").lower()
        if keys in _RISKY_HOTKEYS:
            return f"Pressing system/destructive shortcut: {keys}"

    if action.kind == "open":
        target = action.args.get("target", "")
        if _RISKY_OPEN_RE.search(target):
            return f'Opening privileged/shell target: "{target}"'

    return None

