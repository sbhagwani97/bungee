from __future__ import annotations

import base64
import ctypes
from dataclasses import dataclass, field
import io
import os
import tempfile
from typing import Any

import mss
from PIL import Image


def enable_dpi_awareness() -> None:
    """Ensure mss, UI Automation, and pyautogui share the exact same physical pixel coordinates."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


@dataclass
class UIElement:
    ref: int
    control_type: str
    name: str
    cx: int
    cy: int
    rect: tuple[int, int, int, int]
    is_password: bool = False


@dataclass
class ScreenState:
    png_bytes: bytes
    screen_width: int
    screen_height: int
    image_width: int
    image_height: int
    scale_x: float
    scale_y: float
    active_window: str = ""
    elements: list[UIElement] = field(default_factory=list)
    mime_type: str = "image/jpeg"

    def to_base64(self) -> str:
        return base64.b64encode(self.png_bytes).decode("ascii")

    def save_temp_png(self) -> str:
        suffix = ".jpg" if self.mime_type == "image/jpeg" else ".png"
        fd, path = tempfile.mkstemp(prefix="bungee_", suffix=suffix)
        with os.fdopen(fd, "wb") as f:
            f.write(self.png_bytes)
        return path

    def image_to_screen(self, x: int, y: int) -> tuple[int, int]:
        """Map coordinates from the downscaled screenshot back to real screen pixels."""
        return int(round(x * self.scale_x)), int(round(y * self.scale_y))

    def format_elements_prompt(self) -> str:
        if not self.elements:
            return "(no UI Automation elements found; use image X Y coordinates)"
        lines = []
        for el in self.elements:
            pw = " [PASSWORD]" if el.is_password else ""
            # Also show image-space coordinates so the model can cross-check visually
            ix = int(round(el.cx / self.scale_x))
            iy = int(round(el.cy / self.scale_y))
            lines.append(f"#{el.ref} [{el.control_type}] \"{el.name}\"{pw} @ ({ix}, {iy})")
        return "\n".join(lines)


_INTERACTIVE_TYPES = {
    "ButtonControl",
    "EditControl",
    "HyperlinkControl",
    "MenuItemControl",
    "TabItemControl",
    "ListItemControl",
    "CheckBoxControl",
    "RadioButtonControl",
    "ComboBoxControl",
    "TreeItemControl",
    "DocumentControl",
}


def _find_target_window_control(auto):
    """Return the foreground app control, skipping Bungee's own overlay window."""
    fg = auto.GetForegroundControl()
    my_pid = os.getpid()
    if fg is not None:
        try:
            fg_name = (fg.Name or "").strip().lower()
            fg_pid = getattr(fg, "ProcessId", None)
            if fg_pid != my_pid and fg_name != "bungee":
                return fg
        except Exception:
            return fg

    # Foreground is Bungee itself: walk Windows Z-order to find the topmost real app behind it
    try:
        user32 = ctypes.windll.user32
        GW_HWNDNEXT = 2
        hwnd = user32.GetForegroundWindow()
        seen = 0
        while hwnd and seen < 40:
            hwnd = user32.GetWindow(hwnd, GW_HWNDNEXT)
            seen += 1
            if not hwnd or not user32.IsWindowVisible(hwnd):
                continue
            pid = ctypes.c_ulong(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == my_pid:
                continue
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                continue
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if not title or title.lower() in ("bungee", "program manager"):
                continue
            ctrl = auto.ControlFromHandle(hwnd)
            if ctrl is not None:
                return ctrl
    except Exception:
        pass
    return fg


def _collect_uia_elements(max_elements: int = 60, max_depth: int = 7) -> tuple[str, list[UIElement]]:
    """Inspect the active target Windows app via UI Automation (skipping Bungee itself)."""
    if os.name != "nt":
        return "", []
    try:
        import uiautomation as auto  # type: ignore
    except Exception:
        return "", []

    elements: list[UIElement] = []
    active_title = ""
    try:
        with auto.UIAutomationInitializerInThread(debug=False):
            fg = _find_target_window_control(auto)
            if fg is None:
                return "", []
            active_title = (fg.Name or "").strip()

            queue: list[tuple[Any, int]] = [(fg, 0)]
            seen_centers: set[tuple[int, int, str]] = set()
            visited = 0

            while queue and len(elements) < max_elements and visited < 500:
                ctrl, depth = queue.pop(0)
                visited += 1
                try:
                    ctype = ctrl.ControlTypeName or ""
                    name = (ctrl.Name or "").strip()
                    rect = ctrl.BoundingRectangle
                    if rect and rect.width() > 2 and rect.height() > 2 and rect.left >= -50 and rect.top >= -50:
                        if ctype in _INTERACTIVE_TYPES and (name or ctype == "EditControl"):
                            cx = int((rect.left + rect.right) / 2)
                            cy = int((rect.top + rect.bottom) / 2)
                            label = (name[:60] if name else ctype.replace("Control", ""))
                            key = (cx // 6, cy // 6, label)
                            if key not in seen_centers:
                                seen_centers.add(key)
                                is_pw = bool(getattr(ctrl, "IsPassword", False)) or "password" in label.lower()
                                elements.append(
                                    UIElement(
                                        ref=len(elements) + 1,
                                        control_type=ctype.replace("Control", ""),
                                        name=label,
                                        cx=cx,
                                        cy=cy,
                                        rect=(rect.left, rect.top, rect.right, rect.bottom),
                                        is_password=is_pw,
                                    )
                                )
                    if depth < max_depth:
                        for child in ctrl.GetChildren():
                            queue.append((child, depth + 1))
                except Exception:
                    continue
    except Exception:
        return active_title, elements

    return active_title, elements


def capture_screen(max_width: int = 1024, include_uia: bool = True) -> ScreenState:
    """Capture primary monitor screenshot (fast JPEG) and foreground UI Automation elements."""
    enable_dpi_awareness()
    with mss.mss() as sct:
        mon = sct.monitors[1]  # Primary display
        raw = sct.grab(mon)
        img = Image.frombytes("RGB", raw.size, raw.rgb)
        screen_w, screen_h = raw.size

    if screen_w > max_width:
        ratio = max_width / float(screen_w)
        img_w = max_width
        img_h = int(round(screen_h * ratio))
        img = img.resize((img_w, img_h), Image.Resampling.BILINEAR)
    else:
        img_w, img_h = screen_w, screen_h

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=82, optimize=True)

    active_window, elements = _collect_uia_elements() if include_uia else ("", [])

    return ScreenState(
        png_bytes=buf.getvalue(),
        screen_width=screen_w,
        screen_height=screen_h,
        image_width=img_w,
        image_height=img_h,
        scale_x=screen_w / float(img_w),
        scale_y=screen_h / float(img_h),
        active_window=active_window,
        elements=elements,
        mime_type="image/jpeg",
    )

