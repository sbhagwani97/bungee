from __future__ import annotations

from dataclasses import dataclass, field
import re
import shlex
from typing import Any


@dataclass
class Action:
    kind: str
    args: dict[str, Any] = field(default_factory=dict)
    raw: str = ""


_VALID_BUTTONS = {"left", "right", "middle"}
_VALID_DIRECTIONS = {"up", "down", "left", "right"}
_REF_RE = re.compile(r"^#(\d+)$")


def _parse_int(tok: str) -> int | None:
    try:
        return int(round(float(tok)))
    except ValueError:
        return None


def parse_action_line(line: str) -> Action | None:
    """Parse a single action line from the planner or instant-command matcher."""
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or stripped.startswith("```"):
        return None

    # Strip leading bullet / numbering if the model accidentally adds one
    stripped = re.sub(r"^(?:[-*]|\d+[.)])\s+", "", stripped).strip()
    if not stripped:
        return None

    try:
        tokens = shlex.split(stripped, posix=True)
    except ValueError:
        # Fallback for unmatched quotes in `type` / `say` / `done`
        parts = stripped.split(None, 1)
        if not parts:
            return None
        tokens = parts

    cmd = tokens[0].lower()
    rest = tokens[1:]

    if cmd in ("click", "double", "rightclick"):
        if not rest:
            if cmd == "click":
                return Action("click", {"here": True, "button": "left"}, stripped)
            if cmd == "double":
                return Action("double", {"here": True}, stripped)
            return Action("rightclick", {"here": True}, stripped)

        m = _REF_RE.match(rest[0])
        if m:
            args: dict[str, Any] = {"element": int(m.group(1))}
            if cmd == "click" and len(rest) >= 2 and rest[1].lower() in _VALID_BUTTONS:
                args["button"] = rest[1].lower()
            elif cmd == "click":
                args["button"] = "left"
            return Action(cmd, args, stripped)

        if len(rest) >= 2:
            x, y = _parse_int(rest[0]), _parse_int(rest[1])
            if x is not None and y is not None:
                args = {"x": x, "y": y}
                if cmd == "click":
                    btn = rest[2].lower() if len(rest) >= 3 and rest[2].lower() in _VALID_BUTTONS else "left"
                    args["button"] = btn
                return Action(cmd, args, stripped)
        return None

    if cmd == "move" and len(rest) >= 2:
        x, y = _parse_int(rest[0]), _parse_int(rest[1])
        if x is not None and y is not None:
            return Action("move", {"x": x, "y": y}, stripped)
        return None

    if cmd == "drag" and len(rest) >= 4:
        coords = [_parse_int(t) for t in rest[:4]]
        if all(c is not None for c in coords):
            return Action("drag", {"x1": coords[0], "y1": coords[1], "x2": coords[2], "y2": coords[3]}, stripped)
        return None

    if cmd == "scroll" and rest:
        # Forms:
        #   scroll down [5]
        #   scroll X Y down [5]
        if rest[0].lower() in _VALID_DIRECTIONS:
            direction = rest[0].lower()
            amount = _parse_int(rest[1]) if len(rest) >= 2 else 5
            return Action("scroll", {"direction": direction, "amount": amount or 5}, stripped)
        if len(rest) >= 3 and rest[2].lower() in _VALID_DIRECTIONS:
            x, y = _parse_int(rest[0]), _parse_int(rest[1])
            direction = rest[2].lower()
            amount = _parse_int(rest[3]) if len(rest) >= 4 else 5
            if x is not None and y is not None:
                return Action("scroll", {"x": x, "y": y, "direction": direction, "amount": amount or 5}, stripped)
        return None

    if cmd == "type" and rest:
        m = _REF_RE.match(rest[0])
        if m and len(rest) >= 2:
            text = " ".join(rest[1:])
            return Action("type", {"element": int(m.group(1)), "text": text}, stripped)
        text = " ".join(rest)
        return Action("type", {"text": text}, stripped)

    if cmd == "press" and rest:
        keys = rest[0].lower()
        return Action("press", {"keys": keys}, stripped)

    if cmd == "open" and rest:
        target = " ".join(rest)
        return Action("open", {"target": target}, stripped)

    if cmd == "wait" and rest:
        ms = _parse_int(rest[0])
        if ms is not None:
            return Action("wait", {"ms": max(50, min(ms, 10000))}, stripped)
        return None

    if cmd == "say" and rest:
        return Action("say", {"text": " ".join(rest)}, stripped)

    if cmd == "done":
        return Action("done", {"summary": " ".join(rest) if rest else "Done."}, stripped)

    return None


def parse_plan(output: str) -> list[Action]:
    """Extract all valid action lines from model output."""
    actions: list[Action] = []
    for line in output.splitlines():
        act = parse_action_line(line)
        if act is not None:
            actions.append(act)
    return actions

