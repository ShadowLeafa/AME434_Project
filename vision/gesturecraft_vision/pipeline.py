"""Per-frame pipeline: landmarks -> features -> k-NN -> debounced gesture + events.

Kept separate from the camera loop so it can be driven by recorded data in
tests and evaluation.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

import numpy as np

from .classifier import NONE_LABEL, GestureClassifier, Prediction
from .features import extract_features, finger_curls, normalize_landmarks
from .temporal import GestureStabilizer, SwipeDetector, is_action
from .tracker import HandObservation


@dataclass
class FrameResult:
    t: float
    hand: Optional[HandObservation]
    prediction: Optional[Prediction]
    gesture: str  # stable (debounced) gesture
    held_ms: float
    offset: Optional[np.ndarray]  # palm offset from neutral, roughly -1..1 per axis
    events: List[Dict] = field(default_factory=list)


class GesturePipeline:
    def __init__(
        self,
        classifier: GestureClassifier,
        stabilizer: Optional[GestureStabilizer] = None,
        swipe: Optional[SwipeDetector] = None,
        neutral_palm: Sequence[float] = (0.5, 0.5),
        mirror_left: bool = True,
        rotate: bool = False,
    ):
        self.classifier = classifier
        self.stabilizer = stabilizer or GestureStabilizer()
        self.swipe = swipe
        self.neutral_palm = np.asarray(neutral_palm, dtype=np.float32)
        self.mirror_left = mirror_left
        self.rotate = rotate

    def step(self, hands: List[HandObservation], t: Optional[float] = None) -> FrameResult:
        """Process one frame's detections. ``t`` is in seconds."""
        t = time.time() if t is None else t
        hand = max(hands, key=lambda h: h.score) if hands else None
        events: List[Dict] = []

        pred = None
        offset = None
        if hand is not None:
            feats = extract_features(hand.landmarks, hand.handedness, self.mirror_left, self.rotate)
            pred = self.classifier.predict(feats)
            # Palm offset: x2 so the edge of the frame is about +-1.
            offset = (hand.palm_center - self.neutral_palm) * 2.0
            if self.swipe is not None:
                curls = finger_curls(normalize_landmarks(hand.landmarks, hand.handedness, self.mirror_left))
                direction = self.swipe.update(hand.landmarks, curls, t)
                if direction:
                    events.append({"event": "swipe", "direction": direction})
        elif self.swipe is not None:
            self.swipe.update(None, None, t)

        label = pred.label if pred else NONE_LABEL
        conf = pred.confidence if pred else 0.0
        change = self.stabilizer.update(label, conf, t)
        if change:
            if is_action(change.previous):
                events.append(
                    {"event": "end", "gesture": change.previous, "held_ms": round(change.previous_held_ms, 1)}
                )
            if is_action(change.current):
                events.append({"event": "start", "gesture": change.current, "confidence": round(conf, 3)})

        return FrameResult(
            t=t,
            hand=hand,
            prediction=pred,
            gesture=self.stabilizer.current,
            held_ms=self.stabilizer.held_ms(t),
            offset=offset,
            events=events,
        )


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
        "latency_ms": round(latency_ms, 1),
    }
    if hand is not None:
        msg["hand"] = {
            "handedness": hand.handedness,
            "palm": [round(float(v), 4) for v in hand.palm_center],
            "offset": [round(float(v), 4) for v in result.offset],
        }
    return msg


def event_messages(result: FrameResult, seq: int) -> List[Dict]:
    return [{"type": "event", "seq": seq, "t": round(result.t, 4), **e} for e in result.events]
