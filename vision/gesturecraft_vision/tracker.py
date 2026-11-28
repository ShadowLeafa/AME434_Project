"""MediaPipe hand-landmark tracking.

Wraps the MediaPipe Tasks ``HandLandmarker`` (the ``mp.solutions`` API was
removed from recent MediaPipe releases). Runs on CPU only.
"""

from __future__ import annotations

import os
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import numpy as np

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/latest/hand_landmarker.task"
)
DEFAULT_MODEL_PATH = Path(
    os.environ.get("GESTURECRAFT_CACHE", Path.home() / ".cache" / "gesturecraft")
) / "hand_landmarker.task"

# MediaPipe landmark indices.
WRIST = 0
THUMB_CMC, THUMB_MCP, THUMB_IP, THUMB_TIP = 1, 2, 3, 4
INDEX_MCP, INDEX_PIP, INDEX_DIP, INDEX_TIP = 5, 6, 7, 8
MIDDLE_MCP, MIDDLE_PIP, MIDDLE_DIP, MIDDLE_TIP = 9, 10, 11, 12
RING_MCP, RING_PIP, RING_DIP, RING_TIP = 13, 14, 15, 16
PINKY_MCP, PINKY_PIP, PINKY_DIP, PINKY_TIP = 17, 18, 19, 20
NUM_LANDMARKS = 21

# Bones drawn in the preview window.
HAND_CONNECTIONS = [
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (0, 17), (17, 18), (18, 19), (19, 20),
]


@dataclass
class HandObservation:
    """One detected hand in one frame."""

    landmarks: np.ndarray  # (21, 3): x, y in [0, 1] image coords, z relative depth
    handedness: str  # "Left" or "Right" as reported by MediaPipe
    score: float  # handedness confidence

    @property
    def palm_center(self) -> np.ndarray:
        """Mean of wrist and the four finger MCP joints, (x, y) image coords."""
        idx = [WRIST, INDEX_MCP, MIDDLE_MCP, RING_MCP, PINKY_MCP]
        return self.landmarks[idx, :2].mean(axis=0)


def ensure_model(path: Optional[os.PathLike] = None) -> Path:
    """Return a local path to the hand landmarker model, downloading it once."""
    model_path = Path(path) if path else DEFAULT_MODEL_PATH
    if model_path.exists():
        return model_path
    if path:
        raise FileNotFoundError(f"Model file not found: {model_path}")
    model_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = model_path.with_suffix(".part")
    print(f"Downloading MediaPipe hand model to {model_path} ...")
    urllib.request.urlretrieve(MODEL_URL, tmp)
    tmp.replace(model_path)
    return model_path


class HandTracker:
    """Detects hand landmarks in a stream of BGR frames (OpenCV order)."""

    def __init__(
        self,
        model_path: Optional[os.PathLike] = None,
        num_hands: int = 1,
        min_detection_confidence: float = 0.5,
        min_presence_confidence: float = 0.5,
        min_tracking_confidence: float = 0.5,
    ) -> None:
        from mediapipe.tasks.python import BaseOptions, vision

        options = vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(ensure_model(model_path))),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=num_hands,
            min_hand_detection_confidence=min_detection_confidence,
            min_hand_presence_confidence=min_presence_confidence,
            min_tracking_confidence=min_tracking_confidence,
        )
        self._landmarker = vision.HandLandmarker.create_from_options(options)
        self._last_ts = -1

    def process(self, frame_bgr: np.ndarray, timestamp_ms: float) -> List[HandObservation]:
        """Detect hands in one frame. Timestamps must increase between calls."""
        import cv2
        import mediapipe as mp

        ts = int(timestamp_ms)
        if ts <= self._last_ts:  # VIDEO mode rejects non-increasing timestamps
            ts = self._last_ts + 1
        self._last_ts = ts

        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
        result = self._landmarker.detect_for_video(image, ts)

        hands = []
        for lms, handed in zip(result.hand_landmarks, result.handedness):
            arr = np.array([[p.x, p.y, p.z] for p in lms], dtype=np.float32)
            top = handed[0]
            hands.append(HandObservation(arr, top.category_name, float(top.score)))
        return hands

    def close(self) -> None:
        self._landmarker.close()

    def __enter__(self) -> "HandTracker":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def draw_hand(frame_bgr: np.ndarray, hand: HandObservation, color=(0, 255, 0)) -> None:
    """Draw landmarks and bones onto a frame in place (for preview windows)."""
    import cv2

    h, w = frame_bgr.shape[:2]
    pts = [(int(x * w), int(y * h)) for x, y, _ in hand.landmarks]
    for a, b in HAND_CONNECTIONS:
        cv2.line(frame_bgr, pts[a], pts[b], color, 2)
    for p in pts:
        cv2.circle(frame_bgr, p, 3, (255, 255, 255), -1)
