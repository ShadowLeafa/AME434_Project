"""Webcam / video-file frame source and small preview helpers."""

from __future__ import annotations

import os
import sys
import threading
import time
from typing import Iterator, Optional, Tuple, Union

import numpy as np

WIDTH, HEIGHT = 640, 480  # proposal: low-res capture keeps CPU use down


# Windows' default Media Foundation backend can take 30 s+ to open some
# webcams (or hang); this documented OpenCV switch avoids most of that delay.
os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")


def _backends():
    """Camera backends to try, in order. DirectShow opens fast on Windows."""
    import cv2

    if sys.platform.startswith("win"):
        return [("DirectShow", cv2.CAP_DSHOW), ("Media Foundation", cv2.CAP_MSMF), ("default", cv2.CAP_ANY)]
    if sys.platform == "darwin":
        return [("AVFoundation", cv2.CAP_AVFOUNDATION), ("default", cv2.CAP_ANY)]
    return [("default", cv2.CAP_ANY)]


def _open_with_timeout(open_fn, timeout: float):
    """Run a possibly-hanging camera open in a thread. Returns its result or None on timeout."""
    box = {}

    def work():
        try:
            box["value"] = open_fn()
        except Exception as e:  # noqa: BLE001 - reported to the caller
            box["error"] = e

    th = threading.Thread(target=work, daemon=True)
    th.start()
    th.join(timeout)
    if th.is_alive():
        return None
    if "error" in box:
        raise box["error"]
    return box.get("value")


class FrameSource:
    """Yields ``(frame_bgr, timestamp_s)``.

    ``source`` is a camera index (int) or a video file path. Frames are
    flipped horizontally by default so the preview works like a mirror and
    "left" in the image is the user's left.

    Opening a camera tries each backend in ``_backends()`` with a timeout,
    and only accepts it once a first frame has actually been read.
    """

    def __init__(
        self,
        source: Union[int, str] = 0,
        mirror: bool = True,
        width: int = WIDTH,
        height: int = HEIGHT,
        timeout: float = 10.0,
        verbose: bool = True,
    ):
        import cv2

        self.mirror = mirror
        self.is_file = not isinstance(source, int)
        self._pending = None
        if self.is_file:
            self.cap = cv2.VideoCapture(source)
            if not self.cap.isOpened():
                raise RuntimeError(f"Could not open video file {source!r}")
        else:
            self.cap = self._open_camera(source, width, height, timeout, verbose)
        fps = self.cap.get(cv2.CAP_PROP_FPS)
        self.file_fps = fps if self.is_file and fps and fps > 0 else 30.0
        self._n = 0
        self._t0 = time.time()

    def _open_camera(self, index: int, width: int, height: int, timeout: float, verbose: bool):
        import cv2

        def log(msg):
            if verbose:
                print(msg, file=sys.stderr, flush=True)

        tried = []
        for name, api in _backends():
            log(f"Opening camera {index} ({name})...")

            def open_fn():
                cap = cv2.VideoCapture(index, api)
                if not cap.isOpened():
                    cap.release()
                    return None
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
                # Keep at most one frame queued so tracking (and looking around) uses the newest
                # frame, not one that waited in the driver's buffer. Ignored where unsupported.
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                ok, frame = cap.read()
                if not ok or frame is None:
                    cap.release()
                    return None
                return cap, frame

            try:
                result = _open_with_timeout(open_fn, timeout)
            except Exception as e:  # noqa: BLE001
                result, why = None, f"error: {e}"
            else:
                why = "timed out" if result is None else ""
            if result is not None:
                cap, frame = result
                self._pending = frame
                h, w = frame.shape[:2]
                log(f"Camera ready ({name}, {w}x{h}).")
                return cap
            tried.append(f"{name}: {why or 'no frames'}")
            log(f"  {name} failed ({why or 'no frames'}).")
        raise RuntimeError(
            f"Could not open camera {index} ({'; '.join(tried)}). "
            "Close other apps using the webcam (Zoom, Teams, Camera, browser tabs), "
            "check Windows Settings > Privacy > Camera allows desktop apps, "
            "or try another index with --camera 1."
        )

    def read(self) -> Optional[Tuple[np.ndarray, float]]:
        import cv2

        if self._pending is not None:
            frame, self._pending = self._pending, None
        else:
            ok, frame = self.cap.read()
            if not ok:
                return None
        # Video files use their own clock so evaluation is repeatable.
        t = self._t0 + self._n / self.file_fps if self.is_file else time.time()
        self._n += 1
        if self.mirror:
            frame = cv2.flip(frame, 1)
        return frame, t

    def __iter__(self) -> Iterator[Tuple[np.ndarray, float]]:
        while True:
            item = self.read()
            if item is None:
                return
            yield item

    def close(self) -> None:
        self.cap.release()

    def __enter__(self) -> "FrameSource":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def parse_source(value: str) -> Union[int, str]:
    return int(value) if value.isdigit() else value


# ------------------------------------------------------------------ preview window
#
# The preview is a resizable window. Overlays are drawn at camera resolution
# (640x480); ``show`` then fits the frame to the window's current size and
# draws the text last, at the new size, so a small preview keeps readable text
# instead of shrinking it with the picture. Size: --preview-scale, the + / -
# keys, or dragging the window's edge. --preview-corner snaps it to a corner.

CORNERS = ("top-left", "top-right", "bottom-left", "bottom-right")
MIN_SCALE, MAX_SCALE = 0.25, 2.0
MIN_FONT = 0.42  # smallest text size (cv2 font scale) drawn in a shrunk preview
_STEP = 1.25  # + / - change the size by this factor
_GAP = 8  # px between the window and the screen edge in a corner
_BORDER_W, _BORDER_H = 16, 40  # rough Windows title bar / frame size, for corner placement


class _Preview:
    def __init__(self):
        self.scale = 1.0  # window size / camera frame size
        self.corner: Optional[str] = None
        self.on_change = None  # called with the new scale after + / - or a drag
        self.saved_scale = 1.0
        self.changed_at = 0.0
        self.window_size: Optional[Tuple[int, int]] = None  # size we last asked the window for
        self.frame_size: Optional[Tuple[int, int]] = None
        self.text: dict = {}  # id(frame) -> overlay text drawn after resizing


_preview = _Preview()
_shown: set = set()


def clamp_scale(scale: float) -> float:
    return float(min(MAX_SCALE, max(MIN_SCALE, scale)))


def configure_preview(scale: float = 1.0, corner: Optional[str] = None, on_change=None) -> None:
    """Size (``scale`` x camera resolution) and screen corner for preview windows opened after this."""
    if corner not in (None, *CORNERS):
        raise ValueError(f"corner must be one of {CORNERS}")
    _preview.scale = _preview.saved_scale = clamp_scale(scale)
    _preview.corner = corner
    _preview.on_change = on_change


def preview_scale() -> float:
    """Current preview size (window / camera frame), including + / - and dragging."""
    return _preview.scale


def put_text(frame: np.ndarray, text: str, row: int = 0, color=(255, 255, 255), scale: float = 0.7) -> None:
    """Status text line ``row`` at the top left. Drawn by ``show`` at the window's size."""
    _queue(frame, ("row", text, row, color, scale))


def put_label(frame: np.ndarray, text: str, org: Tuple[int, int], color=(255, 255, 255), scale: float = 1.2) -> None:
    """Text at pixel ``org`` (bottom-left of the text, frame coordinates). Drawn by ``show``."""
    _queue(frame, ("at", text, org, color, scale))


def _queue(frame: np.ndarray, item) -> None:
    items = _preview.text.setdefault(id(frame), [])
    items.append(item)
    while len(_preview.text) > 4:  # frames that were never shown
        _preview.text.pop(next(iter(_preview.text)))


def _draw_text(img: np.ndarray, text: str, org: Tuple[int, int], color, scale: float) -> None:
    import cv2

    # Same thicknesses at every size: OpenCV 5 spaces letters differently at thickness 1, which would
    # misalign the text with its black outline.
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 4, cv2.LINE_AA)
    cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, color, 2, cv2.LINE_AA)


def _wrap(text: str, scale: float, max_w: int) -> list:
    """Split ``text`` at spaces into lines no wider than ``max_w`` px."""
    import cv2

    def width(s):
        return cv2.getTextSize(s, cv2.FONT_HERSHEY_SIMPLEX, scale, 2)[0][0]

    if width(text) <= max_w:
        return [text]
    lines, cur = [], ""
    for word in text.split(" "):
        trial = f"{cur} {word}" if cur else word
        if cur and width(trial) > max_w:
            lines.append(cur)
            cur = word.lstrip()
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


def text_scale(scale: float, fit: float) -> float:
    """Font size for text of size ``scale`` in a frame resized by ``fit``: shrinks with it, down to MIN_FONT."""
    return scale * fit if fit >= 1 else max(scale * fit, min(scale, MIN_FONT))


def render(frame: np.ndarray, fit: float, items=()) -> np.ndarray:
    """``frame`` resized by ``fit`` with the queued text drawn on top at a readable size."""
    import cv2

    h, w = frame.shape[:2]
    if abs(fit - 1.0) < 1e-3:
        img = frame
    else:
        size = (max(1, round(w * fit)), max(1, round(h * fit)))
        img = cv2.resize(frame, size, interpolation=cv2.INTER_AREA if fit < 1 else cv2.INTER_LINEAR)
    iw = img.shape[1]
    margin = max(4, round(12 * min(fit, 1.0)))
    shift = 0  # extra lines pushed down by wrapping
    for item in sorted((i for i in items if i[0] == "row"), key=lambda i: i[2]):
        _, text, row, color, scale = item
        fs = text_scale(scale, fit)
        grow = fs / scale
        step = int(32 * fs / 0.7)
        for j, line in enumerate(_wrap(text, fs, iw - 2 * margin)):
            if j:
                shift += 1
            y = round(30 * grow) + (row + shift) * step
            _draw_text(img, line, (margin, y), color, fs)
    for item in items:
        if item[0] == "at":
            _, text, (x, y), color, scale = item
            _draw_text(img, text, (round(x * fit), round(y * fit)), color, text_scale(scale, fit))
    return img


def _work_area() -> Optional[Tuple[int, int, int, int]]:
    """(left, top, right, bottom) of the screen without the taskbar, or None if unknown."""
    if sys.platform.startswith("win"):
        try:
            import ctypes
            from ctypes import wintypes

            rect = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(rect), 0):  # SPI_GETWORKAREA
                return rect.left, rect.top, rect.right, rect.bottom
        except Exception:  # noqa: BLE001 - placement is best effort
            pass
    try:
        import tkinter

        root = tkinter.Tk()
        root.withdraw()
        w, h = root.winfo_screenwidth(), root.winfo_screenheight()
        root.destroy()
        return 0, 0, w, h
    except Exception:  # noqa: BLE001
        return None


def corner_position(corner: str, size: Tuple[int, int], area: Tuple[int, int, int, int]) -> Tuple[int, int]:
    """Top-left of a window of client ``size`` placed in ``corner`` of the screen ``area``."""
    left, top, right, bottom = area
    w, h = size
    x = left + _GAP if "left" in corner else right - w - _BORDER_W - _GAP
    y = top + _GAP if corner.startswith("top") else bottom - h - _BORDER_H - _GAP
    return max(left, x), max(top, y)


def _place(window: str, size: Tuple[int, int]) -> None:
    import cv2

    if not _preview.corner:
        return
    area = _work_area()
    if area is None:
        return
    try:
        cv2.moveWindow(window, *corner_position(_preview.corner, size, area))
    except cv2.error:
        pass


def _resize(window: str, scale: float) -> None:
    import cv2

    fw, fh = _preview.frame_size
    _preview.scale = clamp_scale(scale)
    _preview.changed_at = time.time()
    size = (round(fw * _preview.scale), round(fh * _preview.scale))
    _preview.window_size = size
    try:
        cv2.resizeWindow(window, *size)
    except cv2.error:
        pass
    _place(window, size)


def _window_fit(window: str, frame_size: Tuple[int, int]) -> Tuple[float, Optional[Tuple[int, int]]]:
    """Scale that fits the frame in the window's current size (follows dragging), and that size."""
    import cv2

    try:
        _, _, ww, wh = cv2.getWindowImageRect(window)
    except (cv2.error, AttributeError):
        return _preview.scale, None
    if ww < 40 or wh < 30:  # not laid out yet
        return _preview.scale, None
    fw, fh = frame_size
    return clamp_scale(min(ww / fw, wh / fh)), (ww, wh)


def show(window: str, frame: np.ndarray) -> int:
    """Show a frame (with its queued text) in a resizable preview window; returns the key pressed (or -1).

    + / - make the window bigger / smaller.
    """
    import cv2

    items = _preview.text.pop(id(frame), [])
    fh, fw = frame.shape[:2]
    if window not in _shown:
        _shown.add(window)
        _preview.frame_size = (fw, fh)
        flags = cv2.WINDOW_NORMAL | getattr(cv2, "WINDOW_KEEPRATIO", 0) | getattr(cv2, "WINDOW_GUI_NORMAL", 0)
        cv2.namedWindow(window, flags)
        _resize(window, _preview.scale)
        try:  # bring the preview in front of the terminal (and keep it above the game)
            cv2.setWindowProperty(window, cv2.WND_PROP_TOPMOST, 1)
        except cv2.error:
            pass
        print(f"Preview window '{window}' is open (Q or Esc closes it, + / - resizes it).", flush=True)
        fit, win = _preview.scale, None
    else:
        fit, win = _window_fit(window, (fw, fh))
        if win is not None and _preview.window_size is not None:
            ew, eh = _preview.window_size
            if abs(win[0] - ew) > 2 or abs(win[1] - eh) > 2:  # the user dragged the window's edge
                _preview.scale = fit
                _preview.window_size = win
                _preview.changed_at = time.time()

    img = render(frame, fit, items)
    if win is not None and (img.shape[1], img.shape[0]) != win and win[0] >= img.shape[1] and win[1] >= img.shape[0]:
        # window not the camera's shape after a drag: pad instead of letting the window stretch the image
        pad = np.zeros((win[1], win[0], 3), dtype=img.dtype)
        y0, x0 = (win[1] - img.shape[0]) // 2, (win[0] - img.shape[1]) // 2
        pad[y0:y0 + img.shape[0], x0:x0 + img.shape[1]] = img
        img = pad
    cv2.imshow(window, img)
    key = cv2.waitKey(1) & 0xFF
    if key in (ord("+"), ord("="), ord("-"), ord("_")):
        _resize(window, _preview.scale * (_STEP if key in (ord("+"), ord("=")) else 1 / _STEP))
    settled = time.time() - _preview.changed_at > 1.0  # save once a drag / key presses stop
    if _preview.on_change is not None and settled and abs(_preview.scale - _preview.saved_scale) > 0.01:
        _preview.saved_scale = _preview.scale
        try:
            _preview.on_change(round(_preview.scale, 2))
        except Exception as e:  # noqa: BLE001 - remembering the size must never stop the preview
            print(f"Could not save the preview size: {e}", file=sys.stderr)
    return key


def brightness(frame: np.ndarray) -> float:
    """Mean luma 0..255, used by the lighting check."""
    import cv2

    return float(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).mean())
