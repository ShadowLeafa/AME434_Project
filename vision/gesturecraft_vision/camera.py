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


def put_text(frame: np.ndarray, text: str, row: int = 0, color=(255, 255, 255), scale: float = 0.7) -> None:
    import cv2

    y = 30 + row * int(32 * scale / 0.7)
    cv2.putText(frame, text, (12, y), cv2.FONT_HERSHEY_SIMPLEX, scale, (0, 0, 0), 4, cv2.LINE_AA)
    cv2.putText(frame, text, (12, y), cv2.FONT_HERSHEY_SIMPLEX, scale, color, 2, cv2.LINE_AA)


_shown: set = set()


def show(window: str, frame: np.ndarray) -> int:
    """Show a frame; returns the key pressed (or -1)."""
    import cv2

    first = window not in _shown
    cv2.imshow(window, frame)
    if first:
        _shown.add(window)
        try:  # bring the preview in front of the terminal the first time
            cv2.setWindowProperty(window, cv2.WND_PROP_TOPMOST, 1)
        except cv2.error:
            pass
        print(f"Preview window '{window}' is open (Q or Esc closes it).", flush=True)
    return cv2.waitKey(1) & 0xFF


def brightness(frame: np.ndarray) -> float:
    """Mean luma 0..255, used by the lighting check."""
    import cv2

    return float(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).mean())
