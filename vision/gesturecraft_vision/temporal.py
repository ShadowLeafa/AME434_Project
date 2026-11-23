"""Frame-to-frame logic: debouncing static gestures and detecting thumb swipes."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Deque, List, Optional, Tuple

import numpy as np

from .classifier import NEUTRAL_LABEL, NONE_LABEL
from .tracker import INDEX_MCP, PINKY_MCP, THUMB_TIP, WRIST

NON_ACTION_LABELS = frozenset({NONE_LABEL, NEUTRAL_LABEL})


def is_action(label: str) -> bool:
    return label not in NON_ACTION_LABELS


@dataclass
class GestureChange:
    previous: str
    current: str
    previous_held_ms: float


class GestureStabilizer:
    """Only switch the reported gesture after it is seen for several frames.

    A new gesture must win ``min_frames`` consecutive frames with at least
    ``min_confidence``. Falling back to ``none`` (hand lost or rejected) uses
    ``release_frames`` so a single dropped frame does not end a held gesture.
    """

    def __init__(self, min_frames: int = 4, min_confidence: float = 0.6, release_frames: int = 3):
        self.min_frames = max(1, min_frames)
        self.min_confidence = min_confidence
        self.release_frames = max(1, release_frames)
        self.current = NONE_LABEL
        self.since_t = 0.0
        self._candidate: Optional[str] = None
        self._count = 0

    def held_ms(self, t: float) -> float:
        return max(0.0, (t - self.since_t) * 1000.0)

    def update(self, label: str, confidence: float, t: float) -> Optional[GestureChange]:
        """Feed one frame (``t`` in seconds). Returns a change when the stable label switches."""
        if label != NONE_LABEL and confidence < self.min_confidence:
            label = NONE_LABEL
        if label == self.current:
            self._candidate, self._count = None, 0
            return None
        if label == self._candidate:
            self._count += 1
        else:
            self._candidate, self._count = label, 1
        needed = self.release_frames if label == NONE_LABEL else self.min_frames
        if self._count < needed:
            return None
        change = GestureChange(self.current, label, self.held_ms(t))
        self.current, self.since_t = label, t
        self._candidate, self._count = None, 0
        return change

    def reset(self, t: float = 0.0) -> None:
        self.current, self.since_t = NONE_LABEL, t
        self._candidate, self._count = None, 0


class SwipeDetector:
    """Detects a quick sideways thumb flick relative to the palm.

    Thumb-tip position is measured relative to the wrist and divided by palm
    size, so moving the whole hand does not count. The other four fingers
    must keep roughly the same shape during the flick, so switching between
    fist and open palm is not mistaken for a swipe.
    """

    def __init__(
        self,
        window_s: float = 0.35,
        min_travel: float = 0.55,
        max_finger_change: float = 0.2,
        cooldown_s: float = 0.6,
    ):
        self.window_s = window_s
        self.min_travel = min_travel
        self.max_finger_change = max_finger_change
        self.cooldown_s = cooldown_s
        self._hist: Deque[Tuple[float, float, np.ndarray]] = deque()
        self._last_fire = -1e9

    def reset(self) -> None:
        self._hist.clear()

    def update(self, landmarks: Optional[np.ndarray], curls: Optional[np.ndarray], t: float) -> Optional[str]:
        """Feed one frame. Returns ``"left"`` / ``"right"`` (image direction) or None."""
        if landmarks is None:
            self.reset()
            return None
        pts = np.asarray(landmarks, dtype=np.float32)
        scale = np.linalg.norm(pts[INDEX_MCP, :2] - pts[WRIST, :2]) + np.linalg.norm(
            pts[PINKY_MCP, :2] - pts[WRIST, :2]
        )
        if scale < 1e-6:
            return None
        thumb_x = float((pts[THUMB_TIP, 0] - pts[WRIST, 0]) / (scale / 2))
        self._hist.append((t, thumb_x, np.asarray(curls[1:], dtype=np.float32)))
        while self._hist and t - self._hist[0][0] > self.window_s:
            self._hist.popleft()
        if len(self._hist) < 3 or t - self._last_fire < self.cooldown_s:
            return None

        xs = np.array([h[1] for h in self._hist])
        fingers = np.stack([h[2] for h in self._hist])
        if float((fingers.max(axis=0) - fingers.min(axis=0)).max()) > self.max_finger_change:
            return None
        travel = xs[-1] - xs[0]
        # Must be mostly one-directional, not jitter.
        steps = np.diff(xs)
        if abs(travel) < self.min_travel or abs(travel) < 0.7 * np.abs(steps).sum():
            return None
        self._last_fire = t
        self._hist.clear()
        return "right" if travel > 0 else "left"


def count_activations(labels: List[str]) -> int:
    """Number of times the stream switches into an action gesture."""
    n, prev = 0, NONE_LABEL
    for lab in labels:
        if lab != prev and is_action(lab):
            n += 1
        prev = lab
    return n
