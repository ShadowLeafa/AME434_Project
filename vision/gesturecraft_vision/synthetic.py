"""Synthetic hand landmarks for tests and pipeline demos.

This is a rough kinematic hand model, NOT a substitute for real calibration
data. It lets the classifier, evaluation and socket code be exercised
without a webcam.
"""

from __future__ import annotations

from typing import Dict, Optional, Sequence

import numpy as np

# Per-finger curl (thumb, index, middle, ring, pinky): 0 straight, 1 folded.
POSES: Dict[str, Sequence[float]] = {
    "open_palm": (0.0, 0.0, 0.0, 0.0, 0.0),
    "fist": (0.8, 1.0, 1.0, 1.0, 1.0),
    "point": (0.8, 0.0, 1.0, 1.0, 1.0),
    "neutral": (0.3, 0.4, 0.45, 0.5, 0.55),
}

_BASES = np.array(
    [[-0.30, -0.25], [-0.35, -1.00], [-0.10, -1.05], [0.15, -1.00], [0.38, -0.88]], dtype=np.float32
)
_SEGMENTS = np.array(
    [[0.40, 0.32, 0.28], [0.45, 0.27, 0.22], [0.50, 0.30, 0.24], [0.46, 0.28, 0.22], [0.36, 0.22, 0.20]],
    dtype=np.float32,
)
_MAX_BEND = np.radians([70.0, 100.0, 70.0])
_DIRS = np.array([[-0.75, -0.66], [-0.1, -1], [0, -1], [0.1, -1], [0.25, -1]], dtype=np.float32)


def hand_landmarks(
    curls: Sequence[float],
    rng: Optional[np.random.Generator] = None,
    noise: float = 0.03,
    jitter_pose: float = 0.08,
    center=(0.5, 0.55),
    size: float = 0.12,
    roll_deg: float = 0.0,
    thumb_offset: float = 0.0,
) -> np.ndarray:
    """Return (21, 3) landmarks in MediaPipe-style image coordinates (right hand)."""
    rng = rng or np.random.default_rng()
    curls = np.clip(np.asarray(curls, dtype=np.float32) + rng.normal(0, jitter_pose, 5), 0, 1.1)
    pts = np.zeros((21, 3), dtype=np.float32)
    for f in range(5):
        base = np.array([*_BASES[f], 0.0], dtype=np.float32)
        if f == 0:
            base[0] += thumb_offset
        d2 = _DIRS[f] / np.linalg.norm(_DIRS[f])
        direction = np.array([d2[0], d2[1], 0.0], dtype=np.float32)
        idx = 1 + f * 4
        pts[idx] = base
        pos = base.copy()
        angle = 0.0
        for j in range(3):
            angle += curls[f] * _MAX_BEND[j]
            if f == 0:  # thumb folds across the palm (+x) and toward camera
                seg = np.array([np.cos(angle) * direction[0] + np.sin(angle) * 0.9,
                                np.cos(angle) * direction[1] + np.sin(angle) * 0.2,
                                -np.sin(angle) * 0.4])
            else:  # fingers fold down toward the wrist and toward the camera
                seg = np.array([direction[0] * np.cos(angle),
                                direction[1] * np.cos(angle) + np.sin(angle) * 0.6,
                                -np.sin(angle)])
            seg = seg / np.linalg.norm(seg)
            pos = pos + seg * _SEGMENTS[f, j]
            pts[idx + 1 + j] = pos
    pts += rng.normal(0, noise, pts.shape).astype(np.float32)
    pts[0] = 0.0
    r = np.radians(roll_deg + rng.normal(0, 6))
    rot = np.array([[np.cos(r), -np.sin(r)], [np.sin(r), np.cos(r)]], dtype=np.float32)
    pts[:, :2] = pts[:, :2] @ rot.T
    s = size * rng.uniform(0.8, 1.25)
    out = pts * s
    out[:, 0] += center[0] + rng.normal(0, 0.05)
    out[:, 1] += center[1] + rng.normal(0, 0.05)
    return out


def make_dataset(per_class: int = 20, poses: Optional[Dict] = None, seed: int = 0, **kw):
    """Return (list of landmark arrays, list of labels)."""
    rng = np.random.default_rng(seed)
    poses = poses or POSES
    lms, labels = [], []
    for name, curls in poses.items():
        for _ in range(per_class):
            lms.append(hand_landmarks(curls, rng, **kw))
            labels.append(name)
    return lms, labels
