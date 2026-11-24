import json

import numpy as np
import pytest

from gesturecraft_vision.classifier import GestureClassifier
from gesturecraft_vision.dataset import to_xy
from gesturecraft_vision.hands import HandAssigner
from gesturecraft_vision.pipeline import GesturePipeline, event_messages, frame_message, roles_for
from gesturecraft_vision.synthetic import POSES, hand_landmarks
from gesturecraft_vision.temporal import GestureStabilizer, SwipeDetector
from gesturecraft_vision.tracker import HandObservation


# In a mirrored webcam image MediaPipe labels the user's right hand "Left" and
# vice versa (measured on a real webcam; see hands.py).
def right_hand(pose, rng, x=0.7):
    return HandObservation(hand_landmarks(POSES[pose], rng, center=(x, 0.55)), "Left", 0.98)


def left_hand(pose, rng, x=0.3):
    """A user's left hand in a mirrored image: the right-hand model mirrored, on the left of the screen."""
    lm = hand_landmarks(POSES[pose], rng, center=(1 - x, 0.55))
    lm[:, 0] = 1.0 - lm[:, 0]
    return HandObservation(lm, "Right", 0.97)


# ------------------------------------------------------------------ assigner
def test_mirrored_webcam_labels_are_swapped(rng):
    """Regression: on a real (mirrored) webcam, MediaPipe called the user's right hand 'Left'."""
    a = HandAssigner()
    assert a.label_side(HandObservation(np.zeros((21, 3), np.float32), "Left", 0.9)) == "right"
    assert HandAssigner(mirrored=False).label_side(HandObservation(np.zeros((21, 3), np.float32), "Left", 0.9)) == "left"


def test_assign_by_label(rng):
    l, r = left_hand("fist", rng), right_hand("point", rng)
    out = HandAssigner().assign([r, l])
    assert out["left"] is l and out["right"] is r


def test_same_label_falls_back_to_screen_position(rng):
    l, r = left_hand("fist", rng), right_hand("point", rng)
    l.handedness = "Left"  # MediaPipe sometimes labels both hands the same
    out = HandAssigner().assign([l, r])
    assert out["left"] is l and out["right"] is r


def test_unmirrored_and_swap_flip_sides(rng):
    l, r = left_hand("fist", rng), right_hand("point", rng)
    out = HandAssigner(mirrored=False).assign([l, r])
    assert out["left"] is r and out["right"] is l
    out = HandAssigner(swap=True).assign([l, r])
    assert out["left"] is r and out["right"] is l


def test_one_frame_label_flip_keeps_side(rng):
    a = HandAssigner()
    r = right_hand("open_palm", rng)
    assert a.assign([r])["right"] is r
    flipped = HandObservation(r.landmarks + 0.005, "Right", 0.6)  # same place, wrong label
    out = a.assign([flipped])
    assert out["right"] is flipped and out["left"] is None


def test_roles_for():
    assert roles_for("left") == {"left": "camera", "right": "gestures"}
    assert roles_for("right") == {"left": "gestures", "right": "camera"}
    assert roles_for("none") == {"left": "gestures", "right": "gestures"}
    with pytest.raises(ValueError):
        roles_for("both")


# ------------------------------------------------------------------ pipeline
@pytest.fixture
def clf(samples):
    return GestureClassifier().fit(*to_xy(samples))


def test_left_hand_gestures_recognized_after_mirroring(clf, rng):
    """Training data is right hands only; the left hand still classifies."""
    pipe = GesturePipeline(clf, roles=roles_for("none"))
    hits = 0
    for pose in ("fist", "point", "open_palm"):
        for _ in range(10):
            res = pipe.step([left_hand(pose, rng)], 0.0)
            hits += res.hands["left"].prediction.label == pose
    assert hits >= 27


def test_two_hands_tracked_independently(clf):
    rng = np.random.default_rng(5)
    pipe = GesturePipeline(clf, GestureStabilizer(min_frames=3, release_frames=2), swipe=SwipeDetector(),
                           neutral_palms={"left": (0.3, 0.55), "right": (0.7, 0.55)})
    events, t = [], 50.0
    script = [("open_palm", "neutral")] * 6 + [("open_palm", "fist")] * 8 + [(None, "fist")] * 5
    for i, (lpose, rpose) in enumerate(script):
        hands = [right_hand(rpose, rng)] + ([left_hand(lpose, rng, x=0.2)] if lpose else [])
        res = pipe.step(hands, t + i / 30)
        events += event_messages(res, i)
        msg = frame_message(res, i, 9.0)
        json.dumps(msg)
        assert msg["hands"]["right"]["role"] == "gestures"
        if lpose:
            assert msg["hands"]["left"]["role"] == "camera"
            assert msg["look"] == msg["hands"]["left"]["offset"]  # look = camera-hand offset
        else:
            assert msg["hands"]["left"] is None and msg["look"] is None
    starts = {(e["hand"], e["gesture"]) for e in events if e["event"] == "start"}
    assert ("left", "open_palm") in starts and ("right", "fist") in starts
    assert all(e["role"] == ("camera" if e["hand"] == "left" else "gestures") for e in events)
    # Top-level fields follow the gesture (right) hand.
    assert res.primary == "right" and res.gesture == "fist" and msg["hand"]["side"] == "right"


def test_no_swipes_from_camera_hand(clf):
    pipe = GesturePipeline(clf, swipe=SwipeDetector())
    assert pipe.swipes["left"] is None and pipe.swipes["right"] is not None


def test_primary_follows_visible_hand_when_both_do_gestures(clf, rng):
    pipe = GesturePipeline(clf, GestureStabilizer(min_frames=1), roles=roles_for("none"))
    res = pipe.step([left_hand("fist", rng)], 1.0)
    assert res.primary == "left" and res.hand is not None
