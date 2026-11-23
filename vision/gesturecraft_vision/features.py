"""Turn raw MediaPipe landmarks into a feature vector for the classifier.

The vector is invariant to where the hand is in the frame and how far it is
from the camera, so a user can gesture anywhere in view. Orientation is kept
by default because the deck lets users calibrate gestures "their own way"
(e.g. a wrist tilt), and rotation invariance would erase that difference.
"""

from __future__ import annotations

import numpy as np

from .tracker import (
    INDEX_MCP,
    MIDDLE_MCP,
    NUM_LANDMARKS,
    PINKY_MCP,
    WRIST,
)

# (mcp, pip, dip, tip) chains for the curl angles; thumb uses (cmc, mcp, ip, tip).
FINGER_CHAINS = [
    (1, 2, 3, 4),
    (5, 6, 7, 8),
    (9, 10, 11, 12),
    (13, 14, 15, 16),
    (17, 18, 19, 20),
]
FINGERTIPS = [4, 8, 12, 16, 20]

# Feature layout: 63 normalized coordinates + 5 curl values + 5 tip distances.
FEATURE_DIM = NUM_LANDMARKS * 3 + 5 + 5

# Depth from MediaPipe is noisier than x/y, so it counts for less.
Z_WEIGHT = 0.5


def _rotation_to_upright(points: np.ndarray) -> np.ndarray:
    """2D rotation that makes the wrist -> middle MCP vector point up (-y)."""
    v = points[MIDDLE_MCP, :2]
    angle = np.arctan2(v[0], -v[1])
    c, s = np.cos(angle), -np.sin(angle)
    return np.array([[c, -s], [s, c]], dtype=np.float32)


def normalize_landmarks(
    landmarks: np.ndarray,
    handedness: str = "Right",
    mirror_left: bool = True,
    rotate: bool = False,
) -> np.ndarray:
    """Center on the wrist, scale by palm size, optionally mirror and rotate.

    Returns a (21, 3) array. ``landmarks`` is (21, 3) in MediaPipe image
    coordinates. Left hands are mirrored so a model trained on one hand can
    read the other.
    """
    pts = np.asarray(landmarks, dtype=np.float32).reshape(NUM_LANDMARKS, 3).copy()
    pts -= pts[WRIST]
    if mirror_left and handedness.lower().startswith("left"):
        pts[:, 0] = -pts[:, 0]
    if rotate:
        pts[:, :2] = pts[:, :2] @ _rotation_to_upright(pts).T
    # Palm size: wrist->index MCP, wrist->pinky MCP, and the MCP-to-MCP width.
    scale = (
        np.linalg.norm(pts[INDEX_MCP, :2])
        + np.linalg.norm(pts[PINKY_MCP, :2])
        + np.linalg.norm(pts[INDEX_MCP, :2] - pts[PINKY_MCP, :2])
    ) / 3.0
    if scale < 1e-6:
        scale = 1.0
    return pts / scale


def finger_curls(points: np.ndarray) -> np.ndarray:
    """Per-finger bend in [0, 1]: 0 is straight, 1 is fully folded back.

    Sum of the two inner joint angles, divided by pi. Rotation invariant.
    """
    curls = np.empty(5, dtype=np.float32)
    for i, (a, b, c, d) in enumerate(FINGER_CHAINS):
        total = 0.0
        for p0, p1, p2 in ((a, b, c), (b, c, d)):
            u = points[p1] - points[p0]
            v = points[p2] - points[p1]
            denom = np.linalg.norm(u) * np.linalg.norm(v)
            cos = float(np.dot(u, v) / denom) if denom > 1e-9 else 1.0
            total += np.arccos(np.clip(cos, -1.0, 1.0))
        curls[i] = total / np.pi
    return np.clip(curls, 0.0, 1.0)


def extract_features(
    landmarks: np.ndarray,
    handedness: str = "Right",
    mirror_left: bool = True,
    rotate: bool = False,
) -> np.ndarray:
    """Feature vector of length ``FEATURE_DIM`` for one hand."""
    pts = normalize_landmarks(landmarks, handedness, mirror_left, rotate)
    weighted = pts.copy()
    weighted[:, 2] *= Z_WEIGHT
    curls = finger_curls(pts)
    tip_dist = np.linalg.norm(pts[FINGERTIPS], axis=1)
    return np.concatenate([weighted.ravel(), curls, tip_dist]).astype(np.float32)
