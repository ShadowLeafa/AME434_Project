import numpy as np

from gesturecraft_vision.features import finger_curls, normalize_landmarks
from gesturecraft_vision.synthetic import POSES, hand_landmarks
from gesturecraft_vision.temporal import GestureStabilizer, SwipeDetector, count_activations


def feed(stab, labels, conf=0.9, dt=1 / 30):
    changes = []
    for i, lab in enumerate(labels):
        c = stab.update(lab, conf, i * dt)
        if c:
            changes.append((i, c.previous, c.current))
    return changes


def test_needs_consecutive_frames():
    s = GestureStabilizer(min_frames=3, release_frames=2)
    changes = feed(s, ["fist", "fist", "point", "fist", "fist", "fist"])
    assert changes == [(5, "none", "fist")]


def test_single_dropped_frame_does_not_release():
    s = GestureStabilizer(min_frames=2, release_frames=3)
    changes = feed(s, ["fist", "fist", "none", "fist", "none", "none", "none"])
    assert changes == [(1, "none", "fist"), (6, "fist", "none")]


def test_low_confidence_counts_as_none():
    s = GestureStabilizer(min_frames=2, min_confidence=0.7)
    assert feed(s, ["fist"] * 5, conf=0.5) == []


def test_held_ms():
    s = GestureStabilizer(min_frames=1)
    s.update("fist", 1.0, 10.0)
    assert abs(s.held_ms(10.5) - 500) < 1e-6


def _thumb_frames(offsets, seed=3, pose="fist"):
    out = []
    for off in offsets:
        rng = np.random.default_rng(seed)  # same randomness every frame -> only the thumb moves
        lm = hand_landmarks(POSES[pose], rng, noise=0.0, jitter_pose=0.0, thumb_offset=off)
        out.append(lm)
    return out


def _run_swipe(frames, det=None, dt=1 / 30):
    det = det or SwipeDetector()
    fired = []
    for i, lm in enumerate(frames):
        r = det.update(lm, finger_curls(normalize_landmarks(lm)), i * dt)
        if r:
            fired.append(r)
    return fired


def test_thumb_swipe_detected_both_directions():
    assert _run_swipe(_thumb_frames(np.linspace(0, -0.9, 8))) == ["left"]
    assert _run_swipe(_thumb_frames(np.linspace(-0.9, 0, 8))) == ["right"]


def test_still_thumb_and_whole_hand_motion_are_not_swipes():
    assert _run_swipe(_thumb_frames([0.0] * 20)) == []
    frames = _thumb_frames([0.0] * 10)
    moved = [lm + np.array([0.04 * i, 0, 0], dtype=np.float32) for i, lm in enumerate(frames)]
    assert _run_swipe(moved) == []


def test_pose_change_is_not_a_swipe():
    rng = np.random.default_rng(1)
    frames = [hand_landmarks(np.array(POSES["fist"]) * (1 - a), np.random.default_rng(5), noise=0, jitter_pose=0)
              for a in np.linspace(0, 1, 8)]
    assert _run_swipe(frames) == []


def test_count_activations():
    seq = ["none", "fist", "fist", "neutral", "fist", "point", "none", "none"]
    assert count_activations(seq) == 3
