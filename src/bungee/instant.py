from __future__ import annotations

import re

from .actions import Action

_SCROLL_RE = re.compile(r"^scroll\s+(up|down|left|right)(?:\s+(\d+|a bit|a little|more))?\.?$", re.I)
_TYPE_RE = re.compile(r"^type\s+(.+?)\.?$", re.I)
_PRESS_RE = re.compile(r"^press\s+(.+?)\.?$", re.I)
_OPEN_RE = re.compile(r"^open\s+(.+?)\.?$", re.I)


def match_instant_command(transcript: str) -> list[Action] | None:
    """Match simple deterministic voice commands locally with zero model latency."""
    text = transcript.strip()
    if not text:
        return None
    low = text.lower().rstrip(".!?")

    if low in ("click", "left click"):
        return [Action("click", {"here": True, "button": "left"}, "click")]
    if low in ("double click", "double-click"):
        return [Action("double", {"here": True}, "double")]
    if low in ("right click", "right-click"):
        return [Action("rightclick", {"here": True}, "rightclick")]

    if low in ("next tab", "switch tab"):
        return [Action("press", {"keys": "ctrl+tab"}, "press ctrl+tab")]
    if low in ("previous tab", "prev tab", "last tab"):
        return [Action("press", {"keys": "ctrl+shift+tab"}, "press ctrl+shift+tab")]
    if low in ("new tab", "open new tab"):
        return [Action("press", {"keys": "ctrl+t"}, "press ctrl+t")]
    if low in ("close tab",):
        return [Action("press", {"keys": "ctrl+w"}, "press ctrl+w")]
    if low in ("reopen tab", "undo close tab"):
        return [Action("press", {"keys": "ctrl+shift+t"}, "press ctrl+shift+t")]

    if low in ("zoom in",):
        return [Action("press", {"keys": "ctrl+="}, "press ctrl+=")]
    if low in ("zoom out",):
        return [Action("press", {"keys": "ctrl+-"}, "press ctrl+-")]
    if low in ("reset zoom",):
        return [Action("press", {"keys": "ctrl+0"}, "press ctrl+0")]

    if low in ("go back", "back"):
        return [Action("press", {"keys": "alt+left"}, "press alt+left")]
    if low in ("go forward", "forward"):
        return [Action("press", {"keys": "alt+right"}, "press alt+right")]
    if low in ("refresh", "reload", "reload page", "refresh page"):
        return [Action("press", {"keys": "ctrl+r"}, "press ctrl+r")]

    if low in ("copy", "copy that"):
        return [Action("press", {"keys": "ctrl+c"}, "press ctrl+c")]
    if low in ("paste", "paste that"):
        return [Action("press", {"keys": "ctrl+v"}, "press ctrl+v")]
    if low in ("undo", "undo that"):
        return [Action("press", {"keys": "ctrl+z"}, "press ctrl+z")]
    if low in ("select all",):
        return [Action("press", {"keys": "ctrl+a"}, "press ctrl+a")]

    if low in ("volume up", "louder"):
        return [Action("press", {"keys": "volumeup"}, "press volumeup")]
    if low in ("volume down", "quieter"):
        return [Action("press", {"keys": "volumedown"}, "press volumedown")]
    if low in ("mute", "unmute", "toggle mute"):
        return [Action("press", {"keys": "volumemute"}, "press volumemute")]
    if low in ("play", "pause", "play pause"):
        return [Action("press", {"keys": "playpause"}, "press playpause")]

    m = _SCROLL_RE.match(low)
    if m:
        direction = m.group(1).lower()
        amt_raw = (m.group(2) or "").lower()
        if amt_raw.isdigit():
            amount = max(1, min(int(amt_raw), 20))
        elif amt_raw in ("a bit", "a little"):
            amount = 3
        elif amt_raw == "more":
            amount = 8
        else:
            amount = 5
        return [Action("scroll", {"direction": direction, "amount": amount}, f"scroll {direction} {amount}")]

    m = _TYPE_RE.match(text)
    if m:
        payload = m.group(1).strip().strip('"')
        # Avoid intercepting multi-step sentences like "type hello and press enter"
        if payload and " and " not in payload.lower():
            return [Action("type", {"text": payload}, f'type "{payload}"')]

    m = _PRESS_RE.match(low)
    if m:
        raw_keys = m.group(1).strip()
        if " and " not in raw_keys:
            normalized = (
                raw_keys.replace("control", "ctrl")
                .replace("escape", "esc")
                .replace("return", "enter")
                .replace("windows", "win")
                .replace(" ", "+")
            )
            normalized = re.sub(r"\++", "+", normalized)
            return [Action("press", {"keys": normalized}, f"press {normalized}")]

    m = _OPEN_RE.match(text)
    if m:
        target = m.group(1).strip().strip('"')
        # Only instant-open single-target requests (not "open chrome and search for cats")
        if target and " and " not in target.lower() and " then " not in target.lower() and len(target.split()) <= 3:
            return [Action("open", {"target": target}, f'open "{target}"')]

    return None

