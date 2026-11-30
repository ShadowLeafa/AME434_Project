import types

import numpy as np

from gesturecraft_vision.cli import _recentre
from gesturecraft_vision.classifier import GestureClassifier
from gesturecraft_vision.dataset import Profile, Sample, to_xy
from gesturecraft_vision.pipeline import GesturePipeline
from gesturecraft_vision.rest import RestGuide, default_shape, guide_for, rest_shapes
from gesturecraft_vision.synthetic import POSES, hand_landmarks, make_dataset
from gesturecraft_vision.tracker import HandObservation


def _neutral_sample(side, center, t, rng):
    lm = hand_landmarks(POSES["neutral"], rng, center=center, noise=0.0)
    if side == "left":
        lm[:, 0] = 2 * center[0] - lm[:, 0]
    return Sample("neutral", lm.tolist(), side.capitalize(), "s", t, {"side": side})


def _pipe(**kw):
    lms, labels = make_dataset(10, seed=1)
    samples = [Sample(l, lm.tolist()) for lm, l in zip(lms, labels)]
    X, y = to_xy(samples)
    return GesturePipeline(GestureClassifier(k=3).fit(X, y), **kw)


def test_rest_shape_is_the_users_own_resting_pose_centred_on_the_palm(rng):
    samples = [_neutral_sample("right", (0.7, 0.5), i, rng) for i in range(5)]
    samples.append(Sample("fist", samples[0].landmarks, "Right", "s", 9, {"side": "right"}))
    shapes = rest_shapes(samples)
    expected = np.mean([s.array[:, :2] - HandObservation(s.array, "Right", 1).palm_center for s in samples[:5]], axis=0)
    assert np.allclose(shapes["right"], expected, atol=1e-5)
    palm = HandObservation(np.c_[shapes["right"], np.zeros(21)], "Right", 1).palm_center
    assert np.allclose(palm, 0, atol=1e-6)
    # no left samples: the right pose mirrored
    assert np.allclose(shapes["left"][:, 0], -shapes["right"][:, 0])


def test_profiles_without_samples_get_a_generic_hand():
    shapes = rest_shapes([])
    for side in ("left", "right"):
        assert shapes[side].shape == (21, 2)
        assert np.abs(shapes[side]).max() < 0.2
    # thumb (landmark 4) points towards the middle of the screen for each hand
    assert shapes["right"][4, 0] < 0 < shapes["left"][4, 0]
    assert np.allclose(default_shape("left")[:, 0], -default_shape("right")[:, 0])


def test_guide_draws_at_the_rest_spot_and_lights_up_when_centred(rng):
    pipe = _pipe(neutral_palms={"left": (0.3, 0.6), "right": (0.7, 0.6)})
    guide = guide_for(pipe, [], {"neutral_palm_left": [0.3, 0.6], "neutral_palm_right": [0.7, 0.6]})
    assert guide.sides == ["left", "right"]
    assert guide.centred("left", np.array([0.31, 0.6]))
    assert not guide.centred("left", np.array([0.4, 0.6]))
    assert not guide.centred("left", None)

    frame = np.zeros((480, 640, 3), np.uint8)
    hands = {"left": types.SimpleNamespace(hand=None, role="camera"),
             "right": types.SimpleNamespace(hand=None, role="gestures")}
    guide.draw(frame, hands)
    ys, xs = np.nonzero(frame.max(axis=2))
    assert len(xs) > 200
    assert xs.min() < 0.3 * 640 < xs.max() and xs.min() < 0.7 * 640 < xs.max()
    # Nothing drawn far from the two hands.
    assert frame[:60].max() == 0


def test_one_hand_profiles_draw_one_outline():
    pipe = _pipe(neutral_palm=(0.5, 0.5))
    guide = guide_for(pipe, [], {"neutral_palm": [0.5, 0.5]})
    assert guide.sides == [pipe.primary_side]


def test_recentre_moves_the_rest_spot_and_saves_it(tmp_path, rng):
    pipe = _pipe(neutral_palms={"left": (0.3, 0.6), "right": (0.7, 0.6)})
    lm = hand_landmarks(POSES["neutral"], rng, center=(0.25, 0.4))
    lm[:, 0] = 0.5 - lm[:, 0]  # mirrored left hand around x = 0.25
    res = pipe.step([HandObservation(lm, "Right", 0.97)], 1.0)
    assert res.hands["left"].hand is not None
    profile = Profile("p", tmp_path)
    settings = profile.load_settings()
    done = _recentre(pipe, res, profile, settings)
    assert done == ["left"]
    palm = res.hands["left"].hand.palm_center
    assert np.allclose(pipe.neutral["left"], palm, atol=1e-4)
    assert np.allclose(profile.load_settings()["neutral_palm_left"], palm, atol=1e-4)
    assert np.allclose(pipe.step([HandObservation(lm, "Right", 0.97)], 1.1).hands["left"].offset, 0, atol=1e-3)
    assert _recentre(pipe, pipe.step([], 1.2), profile, settings) == []


def test_guide_sees_recentring_immediately():
    pipe = _pipe(neutral_palms={"left": (0.3, 0.6), "right": (0.7, 0.6)})
    guide = RestGuide(pipe.neutral, rest_shapes([]), pipe.roles)
    pipe.recentre("left", (0.2, 0.5))
    assert guide.centred("left", np.array([0.2, 0.5]))
