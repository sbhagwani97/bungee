from __future__ import annotations

from contextlib import contextmanager
import ctypes
import os
import re
import subprocess
import time
import webbrowser

import pyautogui
import pyperclip

from .actions import Action
from .capture import ScreenState, enable_dpi_awareness
from .safety import StopSignal, assess_risk


@contextmanager
def _bungee_click_through():
    """Temporarily make Bungee's own overlay click-through so mouse clicks hit apps directly underneath it."""
    if os.name != "nt":
        yield
        return
    user32 = ctypes.windll.user32
    GWL_EXSTYLE = -20
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_LAYERED = 0x00080000
    my_pid = os.getpid()
    modified: list[tuple[int, int]] = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def _cb(hwnd, _lparam):
        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == my_pid and user32.IsWindowVisible(hwnd):
            ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            if not (ex & WS_EX_TRANSPARENT):
                user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED | WS_EX_TRANSPARENT)
                modified.append((hwnd, ex))
        return True

    try:
        user32.EnumWindows(EnumWindowsProc(_cb), 0)
        yield
    finally:
        for hwnd, old_ex in modified:
            try:
                user32.SetWindowLongW(hwnd, GWL_EXSTYLE, old_ex)
            except Exception:
                pass


def _focus_target_if_bungee_focused() -> None:
    """If Bungee currently holds keyboard focus, hand focus back to the topmost real app behind it."""
    if os.name != "nt":
        return
    try:
        user32 = ctypes.windll.user32
        my_pid = os.getpid()
        fg = user32.GetForegroundWindow()
        if not fg:
            return
        fg_pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(fg, ctypes.byref(fg_pid))
        if fg_pid.value != my_pid:
            return
        GW_HWNDNEXT = 2
        hwnd = fg
        for _ in range(40):
            hwnd = user32.GetWindow(hwnd, GW_HWNDNEXT)
            if not hwnd or not user32.IsWindowVisible(hwnd):
                continue
            pid = ctypes.c_ulong(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == my_pid:
                continue
            if user32.GetWindowTextLengthW(hwnd) > 0:
                user32.SetForegroundWindow(hwnd)
                time.sleep(0.06)
                return
    except Exception:
        pass

# Disable pyautogui's default pause so multi-action plans feel snappy, keep failsafe corner enabled
pyautogui.PAUSE = 0.05
pyautogui.FAILSAFE = True

_APP_ALIASES = {
    "chrome": "chrome",
    "google chrome": "chrome",
    "edge": "msedge",
    "microsoft edge": "msedge",
    "firefox": "firefox",
    "notepad": "notepad",
    "calculator": "calc",
    "calc": "calc",
    "explorer": "explorer",
    "file explorer": "explorer",
    "downloads": os.path.join(os.path.expanduser("~"), "Downloads"),
    "desktop": os.path.join(os.path.expanduser("~"), "Desktop"),
    "settings": "ms-settings:",
    "vscode": "code",
    "vs code": "code",
    "spotify": "spotify",
    "paint": "mspaint",
    "snipping tool": "snippingtool",
    "task manager": "taskmgr",
}

_DOMAIN_RE = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+(/.*)?$", re.I)


def speak_windows(text: str) -> None:
    """Speak short replies locally using built-in Windows SAPI TTS (non-blocking)."""
    if os.name != "nt" or not text.strip():
        return
    clean = text.replace("'", " ").replace('"', " ")[:300]
    ps = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.Speak('{clean}')"
    )
    try:
        subprocess.Popen(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass


def _resolve_target_xy(action: Action, screen: ScreenState | None) -> tuple[int, int] | None:
    if "element" in action.args and screen:
        ref = action.args["element"]
        el = next((e for e in screen.elements if e.ref == ref), None)
        if el:
            return el.cx, el.cy
        return None
    if "x" in action.args and "y" in action.args:
        x, y = int(action.args["x"]), int(action.args["y"])
        if screen:
            return screen.image_to_screen(x, y)
        return x, y
    return None


def _open_target(target: str) -> str:
    t = target.strip()
    low = t.lower()
    if low in _APP_ALIASES:
        mapped = _APP_ALIASES[low]
        if mapped.startswith("ms-settings:") or os.path.exists(mapped):
            os.startfile(mapped)  # type: ignore[attr-defined]
        else:
            subprocess.Popen(f'start "" "{mapped}"', shell=True)
        return f"Opened {t}"

    if low.startswith(("http://", "https://")):
        webbrowser.open(t)
        return f"Opened URL {t}"

    if _DOMAIN_RE.match(t):
        url = f"https://{t}"
        webbrowser.open(url)
        return f"Opened URL {url}"

    # Try launching via Windows shell `start`
    subprocess.Popen(f'start "" "{t}"', shell=True)
    return f"Launched {t}"


def _press_keys(keys_str: str) -> None:
    parts = [p.strip().lower() for p in keys_str.split("+") if p.strip()]
    key_map = {
        "control": "ctrl",
        "cmd": "win",
        "command": "win",
        "windows": "win",
        "return": "enter",
        "escape": "esc",
        "del": "delete",
        "pgup": "pageup",
        "pgdn": "pagedown",
    }
    mapped = [key_map.get(p, p) for p in parts]
    if len(mapped) == 1:
        pyautogui.press(mapped[0])
    else:
        pyautogui.hotkey(*mapped)


def execute_action(
    action: Action,
    screen: ScreenState | None,
    *,
    dry_run: bool = False,
    confirm_risky: bool = True,
    speak_replies: bool = False,
    stop_signal: StopSignal | None = None,
    confirm_fn=None,
) -> tuple[bool, str]:
    """Execute one validated Action. Returns (continue_running, status_message)."""
    enable_dpi_awareness()

    if stop_signal and stop_signal.is_stopped:
        return False, "Stopped by user (Esc)"

    if confirm_risky and not dry_run:
        reason = assess_risk(action, screen)
        if reason:
            if speak_replies:
                speak_windows(f"Confirm: {reason}")
            if confirm_fn is not None:
                approved = confirm_fn(reason, action)
            else:
                ans = input(f"\n[SAFETY] {reason}. Allow? [y/N]: ").strip().lower()
                approved = ans in ("y", "yes")
            if not approved:
                return False, f"Blocked by safety gate: {reason}"

    kind = action.kind

    if kind == "say":
        msg = action.args.get("text", "")
        if speak_replies and not dry_run:
            speak_windows(msg)
        return True, f"Say: {msg}"

    if kind == "done":
        summary = action.args.get("summary", "Done.")
        if speak_replies and not dry_run:
            speak_windows(summary)
        return False, f"Done: {summary}"

    if kind == "wait":
        ms = int(action.args.get("ms", 300))
        if dry_run:
            return True, f"[dry-run] wait {ms}ms"
        time.sleep(ms / 1000.0)
        return True, f"Waited {ms}ms"

    if kind == "open":
        target = action.args["target"]
        if dry_run:
            return True, f'[dry-run] open "{target}"'
        return True, _open_target(target)

    if kind == "press":
        keys = action.args["keys"]
        if dry_run:
            return True, f"[dry-run] press {keys}"
        _focus_target_if_bungee_focused()
        _press_keys(keys)
        return True, f"Pressed {keys}"

    if kind == "scroll":
        direction = action.args["direction"]
        amount = int(action.args.get("amount", 5))
        xy = _resolve_target_xy(action, screen)
        if dry_run:
            return True, f"[dry-run] scroll {direction} {amount}" + (f" at {xy}" if xy else "")
        with _bungee_click_through():
            if xy:
                pyautogui.moveTo(xy[0], xy[1])
            clicks = amount * 120
            if direction == "up":
                pyautogui.scroll(clicks)
            elif direction == "down":
                pyautogui.scroll(-clicks)
            elif direction == "left":
                pyautogui.hscroll(-clicks)
            elif direction == "right":
                pyautogui.hscroll(clicks)
        return True, f"Scrolled {direction} {amount}"

    if kind == "move":
        xy = _resolve_target_xy(action, screen)
        if not xy:
            return True, f"Could not resolve target for {action.raw}"
        if dry_run:
            return True, f"[dry-run] move to {xy}"
        with _bungee_click_through():
            pyautogui.moveTo(xy[0], xy[1], duration=0.1)
        return True, f"Moved to {xy}"

    if kind == "drag":
        x1, y1 = int(action.args["x1"]), int(action.args["y1"])
        x2, y2 = int(action.args["x2"]), int(action.args["y2"])
        if screen:
            x1, y1 = screen.image_to_screen(x1, y1)
            x2, y2 = screen.image_to_screen(x2, y2)
        if dry_run:
            return True, f"[dry-run] drag ({x1},{y1}) -> ({x2},{y2})"
        with _bungee_click_through():
            pyautogui.moveTo(x1, y1, duration=0.08)
            pyautogui.dragTo(x2, y2, duration=0.25, button="left")
        return True, f"Dragged ({x1},{y1}) -> ({x2},{y2})"

    if kind in ("click", "double", "rightclick"):
        if action.args.get("here"):
            if dry_run:
                return True, f"[dry-run] {kind} at current cursor"
            with _bungee_click_through():
                if kind == "click":
                    pyautogui.click(button=action.args.get("button", "left"))
                elif kind == "double":
                    pyautogui.doubleClick()
                else:
                    pyautogui.rightClick()
            return True, f"Executed {kind} at cursor"

        xy = _resolve_target_xy(action, screen)
        if not xy:
            return True, f"Could not resolve target for {action.raw}"
        if dry_run:
            return True, f"[dry-run] {kind} at {xy}"
        with _bungee_click_through():
            if kind == "click":
                pyautogui.click(xy[0], xy[1], button=action.args.get("button", "left"))
            elif kind == "double":
                pyautogui.doubleClick(xy[0], xy[1])
            else:
                pyautogui.rightClick(xy[0], xy[1])
            time.sleep(0.06)
        return True, f"Executed {kind} at {xy}"

    if kind == "type":
        text = action.args["text"]
        xy = _resolve_target_xy(action, screen) if "element" in action.args else None
        if dry_run:
            return True, f'[dry-run] type "{text}"' + (f" into {xy}" if xy else "")
        if xy:
            with _bungee_click_through():
                pyautogui.click(xy[0], xy[1])
            time.sleep(0.08)
        else:
            _focus_target_if_bungee_focused()
        # Use clipboard paste for long text or any non-ASCII chars (curly quotes, em-dashes, newlines)
        # because pyautogui.write() silently drops non-ASCII characters and is slow on long paragraphs.
        needs_paste = len(text) > 20 or any(ord(ch) > 126 or ord(ch) < 32 for ch in text)
        if needs_paste:
            prev_clip = None
            try:
                prev_clip = pyperclip.paste()
            except Exception:
                pass
            try:
                pyperclip.copy(text)
                time.sleep(0.04)
                pyautogui.hotkey("ctrl", "v")
                time.sleep(0.25)
            finally:
                if prev_clip is not None:
                    try:
                        pyperclip.copy(prev_clip)
                    except Exception:
                        pass
        else:
            pyautogui.write(text, interval=0.01)
        return True, f'Typed "{text}"'

    return True, f"Ignored unknown action: {action.raw}"

