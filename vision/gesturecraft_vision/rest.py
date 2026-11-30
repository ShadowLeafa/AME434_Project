"""Ghost outlines of each hand at its calibrated resting spot (preview window).

The camera hand steers the view by how far its palm is from where it rested
during calibration, so players need to find that spot again: after a break,
after sitting differently, or to stop turning. The preview draws a faint
outline of each hand in its resting pose and place, plus the look dead zone
around the camera hand's rest spot. The outline lights up when the palm is
back inside the dead zone.

The pose comes from the user's own ``neutral`` calibration samples; profiles
without them get a generic relaxed hand.
"""

from __future__ import annotations

from typing import Dict, Iterable, Mapping, Optional, Sequence

import numpy as np

from .classifier import NEUTRAL_LABEL
from .hands import SIDES
from .tracker import HAND_CONNECTIONS, HandObservation

# Same as the mod's settings.json look defaults; only used for drawing.
DEFAULT_DEAD_ZONE = 0.06
DEFAULT_FULL_SPEED_AT = 0.40

# BGR
_REST = (200, 200, 200)
_CAMERA = (255, 160, 60)
_CENTRED = (80, 220, 80)
_TURNING = (0, 220, 255)


def _palm_center(xy: np.ndarray) -> np.ndarray:
    return HandObservation(np.c_[xy, np.zeros(len(xy))], "Right", 1.0).palm_center


# A relaxed, slightly open hand: reads clearly as a hand outline.
_GENERIC_CURLS = (0.15, 0.1, 0.1, 0.15, 0.2)


def default_shape(side: str, height: float = 0.26) -> np.ndarray:
    """A generic relaxed hand, (21, 2) image coords relative to the palm centre."""
    from .synthetic import hand_landmarks

    pts = hand_landmarks(_GENERIC_CURLS, np.random.default_rng(7), noise=0.0, jitter_pose=0.0,
                         center=(0.0, 0.0), size=1.0)[:, :2]
    pts = pts - pts[0]
    pts = pts / (pts[:, 1].max() - pts[:, 1].min()) * height
    pts = pts - _palm_center(pts)
    if side == "left":  # the model is a right hand as seen in a mirror
        pts[:, 0] = -pts[:, 0]
    return pts.astype(np.float32)


def outline(points_px: np.ndarray, shape_hw) -> list:
    """Silhouette contour(s) of a hand from its 21 landmark pixels: fingers as thick strokes plus the palm."""
    import cv2

    h, w = shape_hw
    pts = np.round(points_px).astype(np.int32)
    span = float(np.linalg.norm(points_px[9] - points_px[0]))  # wrist -> middle knuckle
    thick = max(3, int(span * 0.38))
    mask = np.zeros((h, w), np.uint8)
    cv2.fillConvexPoly(mask, cv2.convexHull(pts[[0, 1, 2, 5, 9, 13, 17]]), 255)
    for a, b in HAND_CONNECTIONS:
        cv2.line(mask, tuple(map(int, pts[a])), tuple(map(int, pts[b])), 255, thick, cv2.LINE_AA)
    for i in (4, 8, 12, 16, 20):  # rounded fingertips
        cv2.circle(mask, tuple(map(int, pts[i])), thick // 2, 255, -1, cv2.LINE_AA)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    return list(contours)


def rest_shapes(samples: Iterable, max_per_side: int = 200) -> Dict[str, np.ndarray]:
    """Average resting pose per side from ``neutral`` samples, relative to the palm centre.

    Uses the newest ``max_per_side`` samples of each side (the latest
    calibration). A side without samples gets the other side's pose mirrored,
    or the generic hand.
    """
    by_side: Dict[str, list] = {s: [] for s in SIDES}
    for s in samples:
        side = (s.meta or {}).get("side")
        if s.label == NEUTRAL_LABEL and side in by_side:
            by_side[side].append(s)
    shapes: Dict[str, np.ndarray] = {}
    for side, items in by_side.items():
        items = sorted(items, key=lambda s: s.t)[-max_per_side:]
        if not items:
            continue
        rel = [a[:, :2] - _palm_center(a[:, :2]) for a in (s.array for s in items)]
        shapes[side] = np.mean(rel, axis=0).astype(np.float32)
    for side in SIDES:
        if side not in shapes:
            other = "right" if side == "left" else "left"
            if other in shapes:
                m = shapes[other].copy()
                m[:, 0] = -m[:, 0]
                shapes[side] = m
            else:
                shapes[side] = default_shape(side)
    return shapes


class RestGuide:
    """Draws the resting-position outlines onto preview frames."""

    def __init__(
        self,
        neutral: Mapping[str, Sequence[float]],
        shapes: Mapping[str, np.ndarray],
        roles: Mapping[str, str],
        sides: Optional[Iterable[str]] = None,
        dead_zone: float = DEFAULT_DEAD_ZONE,
        full_speed_at: float = DEFAULT_FULL_SPEED_AT,
        alpha: float = 0.6,
    ):
        self.neutral = neutral  # live view of the pipeline's rest spots, so re-centring shows at once
        self.shapes = dict(shapes)
        self.roles = dict(roles)
        self.sides = list(sides) if sides is not None else list(SIDES)
        self.dead_zone = dead_zone
        self.full_speed_at = max(full_speed_at, dead_zone + 1e-3)
        self.alpha = alpha
        self._cache: Dict[str, list] = {}
        self._cache_key: Dict[str, tuple] = {}

    def centred(self, side: str, palm: Optional[np.ndarray]) -> bool:
        """Palm inside the dead zone around this side's rest spot (offset = 2 x distance)."""
        if palm is None:
            return False
        off = (np.asarray(palm) - np.asarray(self.neutral[side])) * 2.0
        return float(np.hypot(*off)) <= self.dead_zone

    def _contours(self, side: str, rest: np.ndarray, hw) -> list:
        key = (side, round(float(rest[0]), 4), round(float(rest[1]), 4), hw)
        if self._cache_key.get(side) != key:
            h, w = hw
            px = (self.shapes[side] + rest) * np.array([w, h], dtype=np.float32)
            self._cache[side] = outline(px, hw)
            self._cache_key[side] = key
        return self._cache[side]

    def draw(self, frame: np.ndarray, hands: Mapping) -> None:
        """``hands``: side -> HandResult (or anything with ``.hand`` and ``.role``)."""
        import cv2

        h, w = frame.shape[:2]
        items = []
        for side in self.sides:
            r = hands.get(side)
            palm = r.hand.palm_center if r is not None and r.hand is not None else None
            role = self.roles.get(side, "gestures")
            rest = np.asarray(self.neutral[side], dtype=np.float32)
            centred = self.centred(side, palm)
            color = _CENTRED if centred else (_CAMERA if role == "camera" else _REST)
            items.append((role, rest, palm, centred, color, self._contours(side, rest, (h, w))))

        fill = frame.copy()
        for _, _, _, _, color, contours in items:
            cv2.drawContours(fill, contours, -1, color, -1, cv2.LINE_AA)
        cv2.addWeighted(fill, 0.18, frame, 0.82, 0, dst=frame)

        lines = frame.copy()
        for role, rest, palm, centred, color, contours in items:
            cv2.drawContours(lines, contours, -1, color, 3 if centred else 2, cv2.LINE_AA)
            c = (int(rest[0] * w), int(rest[1] * h))
            cv2.drawMarker(lines, c, color, cv2.MARKER_CROSS, 14, 2)
            if role == "camera":
                # offset = 2 x image distance, so the dead zone radius is dead_zone / 2 in image units.
                for radius, thick in ((self.dead_zone, 2), (self.full_speed_at, 1)):
                    axes = (max(1, int(radius / 2 * w)), max(1, int(radius / 2 * h)))
                    cv2.ellipse(lines, c, axes, 0, 0, 360, color, thick, cv2.LINE_AA)
                if palm is not None and not centred:
                    p = (int(palm[0] * w), int(palm[1] * h))
                    cv2.arrowedLine(lines, c, p, _TURNING, 2, cv2.LINE_AA, tipLength=0.15)
        cv2.addWeighted(lines, self.alpha, frame, 1 - self.alpha, 0, dst=frame)


def guide_for(pipe, samples: Iterable, settings: Mapping, dead_zone: float = DEFAULT_DEAD_ZONE,
              full_speed_at: float = DEFAULT_FULL_SPEED_AT) -> RestGuide:
    """Guide for a ``GesturePipeline``: outlines for each hand that has its own calibrated rest spot."""
    sides = [s for s in SIDES if settings.get(f"neutral_palm_{s}")]
    if not sides:  # older one-hand profile: one shared rest spot
        sides = [pipe.primary_side]
    return RestGuide(pipe.neutral, rest_shapes(samples), pipe.roles, sides, dead_zone, full_speed_at)
