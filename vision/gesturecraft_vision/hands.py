"""Which detected hand is the user's left and which is their right.

MediaPipe's docs say its handedness label assumes a mirrored (selfie) image,
but with the Tasks HandLandmarker on a real webcam (tested on Windows,
2026-11) the label names the user's real hand only for an UN-mirrored image.
The camera source mirrors frames by default, so the label is swapped here.
``MEDIAPIPE_LABEL_ASSUMES_MIRROR`` records that finding in one place, and
``--swap-hands`` remains as a per-setup override.

MediaPipe sometimes gives both hands the same label, or flips one hand's
label for a frame. This module fixes that with two rules:

1. If both hands get the same label, assign by screen position. In a mirrored
   image the user's left hand is on the left of the screen, like a mirror.
2. A hand that stays near where a side's hand was last frame keeps that side,
   so a one-frame label flip does not swap the hands.

Crossing your arms can still swap them; that is a known limit.
"""

from __future__ import annotations

from typing import Dict, List, Optional

import numpy as np

from .tracker import HandObservation

SIDES = ("left", "right")

# False: MediaPipe's label is the user's real hand when the image is NOT mirrored.
# Measured on a real webcam; flip this if a MediaPipe update changes it.
MEDIAPIPE_LABEL_ASSUMES_MIRROR = False


def _other(side: str) -> str:
    return "right" if side == "left" else "left"


class HandAssigner:
    def __init__(self, mirrored: bool = True, swap: bool = False, keep_distance: float = 0.12):
        self.mirrored = mirrored
        self.swap = swap
        self.keep_distance = keep_distance
        self._last: Dict[str, np.ndarray] = {}

    def label_side(self, hand: HandObservation) -> str:
        """Side from MediaPipe's label, corrected for mirroring and the swap option."""
        side = "left" if hand.handedness.lower().startswith("left") else "right"
        if self.mirrored != MEDIAPIPE_LABEL_ASSUMES_MIRROR:
            side = _other(side)
        if self.swap:
            side = _other(side)
        return side

    def _screen_order(self, a: HandObservation, b: HandObservation):
        """(left, right) by screen position."""
        left_first = a.palm_center[0] <= b.palm_center[0]
        if not self.mirrored:
            left_first = not left_first
        if self.swap:
            left_first = not left_first
        return (a, b) if left_first else (b, a)

    def assign(self, hands: List[HandObservation]) -> Dict[str, Optional[HandObservation]]:
        out: Dict[str, Optional[HandObservation]] = {"left": None, "right": None}
        hands = sorted(hands, key=lambda h: -h.score)[:2]
        if len(hands) == 1:
            h = hands[0]
            side = self.label_side(h)
            # Same hand that was just on the other side and close by: keep its side.
            other = _other(side)
            if other in self._last and side not in self._last:
                if np.linalg.norm(h.palm_center - self._last[other]) < self.keep_distance:
                    side = other
            out[side] = h
        elif len(hands) == 2:
            a, b = hands
            sa, sb = self.label_side(a), self.label_side(b)
            if sa == sb:
                left, right = self._screen_order(a, b)
            else:
                left, right = (a, b) if sa == "left" else (b, a)
            out["left"], out["right"] = left, right
        self._last = {s: h.palm_center.copy() for s, h in out.items() if h is not None}
        return out

    def reset(self) -> None:
        self._last = {}
