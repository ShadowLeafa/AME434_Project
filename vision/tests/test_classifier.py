import numpy as np
import pytest

from gesturecraft_vision.classifier import NONE_LABEL, GestureClassifier
from gesturecraft_vision.dataset import to_xy
from gesturecraft_vision.features import extract_features
from gesturecraft_vision.synthetic import hand_landmarks

from .conftest import synthetic_samples



def test_accuracy_on_unseen_synthetic_samples(samples):
    clf = GestureClassifier().fit(*to_xy(samples))
    X, y = to_xy(synthetic_samples(40, seed=7))
    preds = [p.label for p in clf.predict_batch(X)]
    assert np.mean(np.array(preds) == y) >= 0.9


def test_prediction_fields(samples):
    clf = GestureClassifier().fit(*to_xy(samples))
    p = clf.predict(to_xy(samples[:1])[0][0])
    assert p.label == samples[0].label
    assert 0.0 < p.confidence <= 1.0
    assert p.raw_label == p.label


def test_rejects_pose_far_from_training(samples):
    clf = GestureClassifier(reject_factor=2.0).fit(*to_xy(samples))
    rng = np.random.default_rng(0)
    # Random 3D point cloud: nothing like a trained gesture.
    junk = rng.uniform(0, 1, (21, 3)).astype(np.float32)
    assert clf.predict(extract_features(junk)).label == NONE_LABEL


def test_reject_disabled(samples):
    clf = GestureClassifier(reject_factor=0).fit(*to_xy(samples))
    junk = np.random.default_rng(0).uniform(0, 1, (21, 3)).astype(np.float32)
    assert clf.predict(extract_features(junk)).label != NONE_LABEL


def test_k_capped_by_smallest_class(rng):
    X = np.stack([extract_features(hand_landmarks(c, rng)) for c in [(0,) * 5] * 2 + [(1,) * 5] * 8])
    y = ["a"] * 2 + ["b"] * 8
    clf = GestureClassifier(k=5).fit(X, y)
    assert clf.predict(X[0]).raw_label == "a"


def test_save_load_round_trip(tmp_path, samples):
    X, y = to_xy(samples)
    clf = GestureClassifier(k=3, reject_factor=1.5).fit(X, y)
    path = tmp_path / "m.npz"
    clf.save(path, extra={"profile": "t"})
    loaded = GestureClassifier.load(path)
    assert loaded.k == 3 and loaded.reject_factor == 1.5
    assert loaded.labels == clf.labels
    assert loaded.meta["extra"]["profile"] == "t"
    assert [p.label for p in loaded.predict_batch(X)] == [p.label for p in clf.predict_batch(X)]


def test_bad_training_input(samples):
    X, y = to_xy(samples)
    with pytest.raises(ValueError):
        GestureClassifier().fit(X[:3], ["fist"] * 3)
    with pytest.raises(ValueError):
        GestureClassifier().fit(X[:4], ["none", "none", "fist", "fist"])
    with pytest.raises(RuntimeError):
        GestureClassifier().predict(X[0])


def test_near_duplicate_calibration_does_not_reject_everything():
    """Users often hold very still while recording; live frames still vary more."""
    from gesturecraft_vision.synthetic import POSES

    still = {}
    for i, (name, curls) in enumerate(POSES.items()):
        rng = np.random.default_rng(100 + i)
        base = hand_landmarks(curls, rng)
        still[name] = [base + rng.normal(0, 0.0005, base.shape).astype(np.float32) for _ in range(15)]
    X = np.stack([extract_features(lm) for v in still.values() for lm in v])
    y = [k for k, v in still.items() for _ in v]
    clf = GestureClassifier().fit(X, y)
    live_rng = np.random.default_rng(99)
    preds = [
        clf.predict(extract_features(still[name][0] + live_rng.normal(0, 0.003, (21, 3)).astype(np.float32))).label
        for name in POSES
        for _ in range(10)
    ]
    expected = [name for name in POSES for _ in range(10)]
    assert np.mean(np.array(preds) == np.array(expected)) >= 0.9


def test_large_recordings_are_thinned_and_stay_fast():
    import time as _time


    X, y = to_xy(synthetic_samples(600, seed=3))  # 2400 samples
    t0 = _time.perf_counter()
    clf = GestureClassifier(max_per_class=300).fit(X, y)
    fit_s = _time.perf_counter() - t0
    assert len(clf._y) == 4 * 300 and clf.labels == sorted(set(y))
    t0 = _time.perf_counter()
    for row in X[:100]:
        clf.predict(row)
    per_ms = (_time.perf_counter() - t0) * 10
    assert fit_s < 5 and per_ms < 10, (fit_s, per_ms)


def test_thinning_keeps_samples_from_whole_recording():
    X, y = to_xy(synthetic_samples(50, seed=4))
    clf = GestureClassifier(max_per_class=10).fit(X, y)
    first_fist = np.flatnonzero(y == "fist")
    kept = [i for i in range(len(X)) if any(np.array_equal(X[i], r) for r in clf._X)]
    kept_fist = [i for i in kept if y[i] == "fist"]
    assert kept_fist[0] == first_fist[0] and kept_fist[-1] == first_fist[-1]
