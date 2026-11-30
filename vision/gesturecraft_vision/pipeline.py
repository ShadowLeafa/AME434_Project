"""Per-frame pipeline: landmarks -> features -> k-NN -> debounced gesture + events.

Kept separate from the camera loop so it can be driven by recorded data in
tests and evaluation.
"""

from __future__ import annotations

import copy
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

import numpy as np

from .classifier import NONE_LABEL, GestureClassifier, Prediction
from .features import extract_features, finger_curls, normalize_landmarks
from .temporal import GestureStabilizer, SwipeDetector, is_action
from .hands import SIDES, HandAssigner
from .tracker import HandObservation


CAMERA, GESTURES = "camera", "gestures"
DEFAULT_ROLES = {"left": CAMERA, "right": GESTURES}


def roles_for(camera_hand: str) -> Dict[str, str]:
    """``camera_hand`` is "left", "right" or "none" (both hands do gestures)."""
    if camera_hand == "none":
        return {"left": GESTURES, "right": GESTURES}
    if camera_hand not in SIDES:
        raise ValueError(f"camera hand must be left, right or none, not {camera_hand!r}")
    return {side: CAMERA if side == camera_hand else GESTURES for side in SIDES}


@dataclass
class HandResult:
    side: str  # the user's "left" or "right" hand
    role: str  # "camera" or "gestures"
    hand: Optional[HandObservation]
    prediction: Optional[Prediction]
    gesture: str  # stable (debounced) gesture
    held_ms: float
    offset: Optional[np.ndarray]  # palm offset from this hand's neutral, roughly -1..1


@dataclass
class FrameResult:
    t: float
    hand: Optional[HandObservation]  # the primary gesture hand (see GesturePipeline)
    prediction: Optional[Prediction]
    gesture: str  # stable (debounced) gesture of the primary gesture hand
    held_ms: float
    offset: Optional[np.ndarray]  # palm offset from neutral, roughly -1..1 per axis
    events: List[Dict] = field(default_factory=list)
    hands: Dict[str, HandResult] = field(default_factory=dict)
    primary: str = "right"


class GesturePipeline:
    """Recognizes up to two hands per frame, each with its own debouncing.

    Every visible hand is classified. ``roles`` says what each hand is for:
    the ``camera`` hand's palm offset is meant for looking around and it gets
    no swipe detection; ``gestures`` hands get swipes too. The top-level
    fields of ``FrameResult`` describe the primary gesture hand, which keeps
    one-hand clients working.
    """

    def __init__(
        self,
        classifier: GestureClassifier,
        stabilizer: Optional[GestureStabilizer] = None,
        swipe: Optional[SwipeDetector] = None,
        neutral_palm: Sequence[float] = (0.5, 0.5),
        mirror_left: bool = True,
        rotate: bool = False,
        roles: Optional[Dict[str, str]] = None,
        neutral_palms: Optional[Dict[str, Sequence[float]]] = None,
        assigner: Optional[HandAssigner] = None,
    ):
        self.classifier = classifier
        self.mirror_left = mirror_left
        self.rotate = rotate
        self.roles = dict(roles or DEFAULT_ROLES)
        self.assigner = assigner or HandAssigner()
        template = stabilizer or GestureStabilizer()
        self.stabilizers = {side: copy.deepcopy(template) for side in SIDES}
        self.swipes = {
            side: (copy.deepcopy(swipe) if swipe is not None and self.roles[side] == GESTURES else None)
            for side in SIDES
        }
        self.neutral = {side: np.asarray(neutral_palm, dtype=np.float32) for side in SIDES}
        for side, pos in (neutral_palms or {}).items():
            if pos is not None:
                self.neutral[side] = np.asarray(pos, dtype=np.float32)
        self._primary = "right" if self.roles["right"] == GESTURES else "left"

    @property
    def primary_side(self) -> str:
        """The side whose gesture is reported as the primary (v1) hand."""
        return self._primary

    def recentre(self, side: str, palm: Sequence[float]) -> None:
        """Make ``palm`` the new resting position (zero offset) of that hand."""
        self.neutral[side] = np.asarray(palm, dtype=np.float32)

    @property
    def stabilizer(self) -> GestureStabilizer:
        return self.stabilizers[self._primary]

    def _step_hand(self, side: str, hand: Optional[HandObservation], t: float, events: List[Dict]) -> HandResult:
        role = self.roles[side]
        pred = offset = None
        swipe = self.swipes[side]
        if hand is not None:
            # Mirror by the resolved side, not MediaPipe's raw label, which can be
            # wrong for one hand when both are visible (calibration does the same).
            label = side.capitalize()
            feats = extract_features(hand.landmarks, label, self.mirror_left, self.rotate)
            pred = self.classifier.predict(feats)
            # x2 so the edge of the frame is about +-1.
            offset = (hand.palm_center - self.neutral[side]) * 2.0
            if swipe is not None:
                curls = finger_curls(normalize_landmarks(hand.landmarks, label, self.mirror_left))
                direction = swipe.update(hand.landmarks, curls, t)
                if direction:
                    events.append({"event": "swipe", "direction": direction, "hand": side, "role": role})
        elif swipe is not None:
            swipe.update(None, None, t)

        stab = self.stabilizers[side]
        label = pred.label if pred else NONE_LABEL
        conf = pred.confidence if pred else 0.0
        change = stab.update(label, conf, t)
        if change:
            if is_action(change.previous):
                events.append({"event": "end", "gesture": change.previous, "hand": side, "role": role,
                               "held_ms": round(change.previous_held_ms, 1)})
            if is_action(change.current):
                events.append({"event": "start", "gesture": change.current, "hand": side, "role": role,
                               "confidence": round(conf, 3)})
        return HandResult(side, role, hand, pred, stab.current, stab.held_ms(t), offset)

    def step(self, hands: List[HandObservation], t: Optional[float] = None) -> FrameResult:
        """Process one frame's detections. ``t`` is in seconds."""
        t = time.time() if t is None else t
        events: List[Dict] = []
        sides = self.assigner.assign(hands)
        results = {side: self._step_hand(side, sides[side], t, events) for side in SIDES}

        # Primary = a gesture-role hand; when both hands do gestures, the visible one.
        gesture_sides = [s for s in ("right", "left") if self.roles[s] == GESTURES]
        if gesture_sides and results[self._primary].hand is None:
            visible = [s for s in gesture_sides if results[s].hand is not None]
            if visible:
                self._primary = visible[0]
        p = results[self._primary] if gesture_sides else HandResult("right", CAMERA, None, None, NONE_LABEL, 0.0, None)
        return FrameResult(
            t=t,
            hand=p.hand,
            prediction=p.prediction,
            gesture=p.gesture,
            held_ms=p.held_ms,
            offset=p.offset,
            events=events,
            hands=results,
            primary=self._primary,
        )


def _hand_json(r: HandResult) -> Optional[Dict]:
    if r.hand is None:
        return None
    return {
        "role": r.role,
        "gesture": r.gesture,
        "held_ms": round(r.held_ms, 1),
        "raw": r.prediction.label if r.prediction else NONE_LABEL,
        "confidence": round(r.prediction.confidence, 3) if r.prediction else 0.0,
        "palm": [round(float(v), 4) for v in r.hand.palm_center],
        "offset": [round(float(v), 4) for v in r.offset],
    }


def _look(result: FrameResult) -> Optional[List[float]]:
    """Offset of the camera-role hand, or None if it is not visible / not configured."""
    for r in result.hands.values():
        if r.role == CAMERA and r.hand is not None:
            return [round(float(v), 4) for v in r.offset]
    return None


def frame_message(result: FrameResult, seq: int, latency_ms: float) -> Dict:
    """The per-frame ``frame`` message described in docs/INTERFACE.md."""
    hand = result.hand
    pred = result.prediction
    msg: Dict = {
        "type": "frame",
        "seq": seq,
        "t": round(result.t, 4),
        "gesture": result.gesture,
        "held_ms": round(result.held_ms, 1),
        "raw": pred.label if pred else NONE_LABEL,
        "confidence": round(pred.confidence, 3) if pred else 0.0,
        "hand": None,
        "hands": {side: _hand_json(r) for side, r in result.hands.items()},
        "look": _look(result),
        "latency_ms": round(latency_ms, 1),
    }
    if hand is not None:
        msg["hand"] = {
            "side": result.primary,
            "handedness": hand.handedness,
            "palm": [round(float(v), 4) for v in hand.palm_center],
            "offset": [round(float(v), 4) for v in result.offset],
        }
    return msg


def event_messages(result: FrameResult, seq: int) -> List[Dict]:
    return [{"type": "event", "seq": seq, "t": round(result.t, 4), **e} for e in result.events]
