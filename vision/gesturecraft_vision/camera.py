"""Webcam / video-file frame source and small preview helpers."""

from __future__ import annotations

import time
from typing import Iterator, Optional, Tuple, Union

import numpy as np

WIDTH, HEIGHT = 640, 480  # proposal: low-res capture keeps CPU use down


class FrameSource:
    """Yields ``(frame_bgr, timestamp_s)``.

    ``source`` is a camera index (int) or a video file path. Frames are
    flipped horizontally by default so the preview works like a mirror and
    "left" in the image is the user's left.
    """

    def __init__(self, source: Union[int, str] = 0, mirror: bool = True, width: int = WIDTH, height: int = HEIGHT):
        import cv2

        self.mirror = mirror
        self.is_file = not isinstance(source, int)
        self.cap = cv2.VideoCapture(source)
        if not self.cap.isOpened():
            raise RuntimeError(f"Could not open video source {source!r}")
        if not self.is_file:
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        fps = self.cap.get(cv2.CAP_PROP_FPS)
        self.file_fps = fps if self.is_file and fps and fps > 0 else 30.0
        self._n = 0
        self._t0 = time.time()

    def read(self) -> Optional[Tuple[np.ndarray, float]]:
        import cv2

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


def show(window: str, frame: np.ndarray) -> int:
    """Show a frame; returns the key pressed (or -1)."""
    import cv2

    cv2.imshow(window, frame)
    return cv2.waitKey(1) & 0xFF


def brightness(frame: np.ndarray) -> float:
    """Mean luma 0..255, used by the lighting check."""
    import cv2

    return float(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).mean())
