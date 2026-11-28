import numpy as np

from gesturecraft_vision.dataset import load_samples
from gesturecraft_vision.features import FEATURE_DIM, extract_features, finger_curls, normalize_landmarks
from gesturecraft_vision.synthetic import POSES, hand_landmarks

from .conftest import FIXTURES


def test_feature_dim(rng):
    f = extract_features(hand_landmarks(POSES["fist"], rng))
    assert f.shape == (FEATURE_DIM,)
    assert np.all(np.isfinite(f))


def test_translation_and_scale_invariant(rng):
    lm = hand_landmarks(POSES["point"], rng)
    moved = lm.copy()
    moved[:, :2] = (moved[:, :2] - 0.5) * 1.7 + 0.3
    moved[:, 2] *= 1.7
    np.testing.assert_allclose(extract_features(lm), extract_features(moved), atol=1e-4)


def test_left_hand_is_mirrored(rng):
    lm = hand_landmarks(POSES["point"], rng)
    left = lm.copy()
    left[:, 0] = 1.0 - left[:, 0]
    np.testing.assert_allclose(
        extract_features(lm, "Right"), extract_features(left, "Left"), atol=1e-4
    )


def test_rotation_option(rng):
    lm = hand_landmarks(POSES["open_palm"], rng)
    pts = normalize_landmarks(lm, rotate=True)
    # wrist -> middle MCP points straight up after rotation
    v = pts[9, :2]
    assert abs(v[0]) < 1e-4 and v[1] < 0


def test_curls_on_real_mediapipe_landmarks():
    """Landmarks extracted by MediaPipe from real photos (see fixtures/)."""
    by_label = {s.label: s for s in load_samples(FIXTURES / "real_hands.jsonl")}
    point = finger_curls(normalize_landmarks(by_label["point"].array))
    fist = finger_curls(normalize_landmarks(by_label["fist"].array))
    victory = finger_curls(normalize_landmarks(by_label["victory"].array))
    assert point[1] < 0.3 and min(point[2:]) > 0.7  # index straight, others folded
    assert min(fist[1:]) > 0.7  # all four fingers folded
    assert victory[1] < 0.3 and victory[2] < 0.3 and victory[3] > 0.7
