import csv
import json
import socket
import threading
import time

import numpy as np
import pytest

from gesturecraft_vision import cli, testmode
from gesturecraft_vision.classifier import GestureClassifier
from gesturecraft_vision.dataset import Profile, append_samples, to_xy
from gesturecraft_vision.pipeline import GesturePipeline
from gesturecraft_vision.synthetic import POSES, hand_landmarks
from gesturecraft_vision.temporal import GestureStabilizer
from gesturecraft_vision.testmode import (
    ModStatusListener,
    TestMode,
    Trial,
    attach_game_actions,
    make_plan,
    summarize,
    to_markdown,
    write_outputs,
)
from gesturecraft_vision.tracker import HandObservation

from .conftest import synthetic_samples

FPS = 30.0


def _hand(pose, rng):
    # The user's right hand is labelled "Left" by MediaPipe on the mirrored feed.
    return HandObservation(hand_landmarks(POSES[pose], rng), "Left", 0.99)


class SimUser:
    """Pretend user: forms the prompted gesture ``react_s`` after each prompt.

    ``answers`` overrides the gesture made for a trial number (1-based), to
    test misses.
    """

    def __init__(self, tm, react_s=0.3, answers=None, seed=1):
        self.tm, self.react_s, self.answers = tm, react_s, answers or {}
        self.rng = np.random.default_rng(seed)

    def pose(self, t):
        tm = self.tm
        if tm.phase in ("settle", "score") and t - tm.trial.prompt_t >= self.react_s:
            return self.answers.get(tm.trial.index, tm.trial.target)
        return "neutral"

    def hands(self, t):
        return [_hand(self.pose(t), self.rng)]


@pytest.fixture
def pipe(samples):
    clf = GestureClassifier().fit(*to_xy(samples))
    return GesturePipeline(clf, GestureStabilizer(min_frames=4), neutral_palm=(0.5, 0.5))


def _drive(tm, pipe, user, t0=1000.0, max_frames=10000):
    t = t0
    for _ in range(max_frames):
        res = pipe.step(user.hands(t), t)
        tm.step(res, sent_t=t + 0.002)  # pretend sending takes 2 ms
        if tm.done:
            return t
        t += 1 / FPS
    raise AssertionError("test mode did not finish")


def test_make_plan_skips_neutral_and_repeats():
    plan = make_plan(["fist", "point", "neutral"], 3, seed=4)
    assert sorted(plan) == ["fist"] * 3 + ["point"] * 3
    assert plan == make_plan(["fist", "point", "neutral"], 3, seed=4)


def test_trials_accuracy_and_vision_latency(pipe):
    tm = TestMode(make_plan(["fist", "point", "open_palm"], 2, seed=0), idle_seconds=2)
    user = SimUser(tm, react_s=0.3, answers={2: "open_palm" if tm.trials[1].target != "open_palm" else "fist"})
    _drive(tm, pipe, user)
    assert [t.correct for t in tm.trials].count(False) == 1
    assert not tm.trials[1].correct
    for tr in tm.trials:
        if tr.correct:
            # onset ~ prompt + reaction; start event after the 4-frame debounce
            assert tr.reaction_ms == pytest.approx(300, abs=40)
            assert tr.vision_latency_ms == pytest.approx(3 / FPS * 1000 + 2, abs=1)
    report = summarize(tm, processing_ms=[5.0, 6.0])
    assert report["accuracy"]["n"] == 6
    assert report["accuracy"]["accuracy"] == pytest.approx(5 / 6, abs=1e-3)
    assert report["latency"]["headline_source"] == "vision"
    assert report["latency"]["meets_target"]
    assert report["idle"]["measured"] and report["idle"]["activations"] == 0
    assert report["idle"]["meets_target"]


def test_idle_counts_false_activations(pipe):
    tm = TestMode([], idle_seconds=6)
    rng = np.random.default_rng(3)
    t = 0.0
    while not tm.done:
        # one stray fist for 0.5 s in the middle of the idle part
        pose = "fist" if 5.0 <= t < 5.5 else "neutral"
        tm.step(pipe.step([_hand(pose, rng)], t))
        t += 1 / FPS
    rep = summarize(tm)
    assert rep["idle"]["activations"] == 1
    assert rep["idle"]["duration_s"] == pytest.approx(6, abs=0.1)
    assert rep["idle"]["per_min"] == pytest.approx(10, abs=0.2)
    assert not rep["idle"]["meets_target"]


def _trial(target="fist", prompt=10.0, onset=10.3, end=12.5, hand="right"):
    tr = Trial(1, target, prompt_t=prompt, end_t=end, hand=hand, predicted=target, correct=True)
    tr.onset_t, tr.detected_t, tr.sent_t = onset, onset + 0.1, onset + 0.11
    return tr


def test_attach_game_actions_picks_first_key_press():
    tr = _trial()
    actions = [
        {"type": "action", "t": 9.0, "phase": "tap", "action": "attack", "gesture": "fist", "hand": "right"},
        {"type": "action", "t": 10.45, "phase": "start", "action": "mine", "context": "looking_at_block",
         "gesture": "fist", "hand": "left", "latency_ms": 30},  # camera hand, not this trial
        {"type": "action", "t": 10.5, "phase": "start", "action": "mine", "context": "looking_at_block",
         "gesture": "fist", "hand": "right", "latency_ms": 90.0},
        {"type": "action", "t": 12.6, "phase": "end", "action": "mine", "gesture": "fist", "hand": "right"},
    ]
    attach_game_actions([tr], actions)
    assert tr.game_action == "mine" and tr.game_context == "looking_at_block"
    assert tr.game_latency_ms == pytest.approx(200.0)
    assert tr.mod_latency_ms == 90.0


def test_attach_game_actions_explains_missing_press():
    tr = _trial("point")
    attach_game_actions([tr], [{"t": 10.5, "phase": "blocked", "action": "place", "gesture": "point",
                                "hand": "right", "detail": "not allowed"}])
    assert tr.game_latency_ms is None and "blocked" in tr.note
    tr2 = _trial("point")
    attach_game_actions([tr2], [])
    assert "no game action" in tr2.note


def test_swipe_trials(pipe):
    tm = TestMode(["swipe_left"], relax=0.2, settle=0.5, window=0.5, idle_seconds=0)
    tr = tm.trials[0]
    from gesturecraft_vision.pipeline import FrameResult

    t = 0.0
    while not tm.done:
        events = []
        if tm.phase == "settle" and tr.detected_t is None and t - tr.prompt_t > 0.2:
            events = [{"event": "swipe", "direction": "left", "hand": "right", "role": "gestures"}]
        tm.step(FrameResult(t, None, None, "neutral", 0.0, None, events), t)
        t += 1 / FPS
    assert tr.correct and tr.predicted == "swipe_left"
    attach_game_actions([tr], [{"t": tr.detected_t + 0.06, "phase": "tap", "action": "hotbar_prev",
                                "gesture": "swipe_left", "hand": "right", "latency_ms": 60}])
    assert tr.game_latency_ms == pytest.approx(60, abs=0.5)


def test_report_with_game_and_outputs(tmp_path):
    tm = TestMode(["fist", "point"], idle_seconds=60)
    tm.trials[0] = _trial("fist", 10, 10.3, 12.5)
    tm.trials[1] = _trial("point", 14, 14.4, 16.5)
    tm.trials[1].index = 2
    tm.trials[1].predicted, tm.trials[1].correct = "fist", False
    tm.idle_start_t, tm.idle_end_t = 20.0, 80.0
    tm.idle_events = [{"t": 30.0, "event": "start", "gesture": "fist", "hand": "right", "role": "gestures"}]
    actions = [
        {"t": 10.55, "phase": "start", "action": "mine", "gesture": "fist", "hand": "right", "latency_ms": 150},
        {"t": 14.62, "phase": "tap", "action": "place", "gesture": "point", "hand": "right", "latency_ms": 120},
        {"t": 30.05, "phase": "start", "action": "mine", "gesture": "fist", "hand": "right", "latency_ms": 40},
        {"t": 30.6, "phase": "end", "action": "mine", "gesture": "fist", "hand": "right"},
    ]
    rep = summarize(tm, actions, game_connected=True)
    assert rep["latency"]["headline_source"] == "game"
    assert rep["latency"]["game"]["mean_ms"] == pytest.approx(235, abs=0.5)
    assert rep["latency"]["meets_target"]
    assert rep["accuracy"]["accuracy"] == 0.5 and rep["idle"]["source"] == "game"
    assert rep["idle"]["activations"] == 1 and rep["idle"]["per_min"] == 1.0
    md = to_markdown(rep)
    assert "| Gesture accuracy (%) | 70 or higher | 50.0 (1/2 trials) | **no** |" in md
    assert "| Input latency (ms) | 300 or less | 235 mean" in md
    assert "| False activations (per min) | 5 or less | 1.0 (1 in 60 s idle, counted from game) | yes |" in md
    paths = write_outputs(rep, tmp_path, stamp="x")
    rows = list(csv.DictReader(open(paths["trials_csv"], encoding="utf-8")))
    assert [r["target"] for r in rows] == ["fist", "point"]
    assert rows[0]["game_latency_ms"] == "250.0" and rows[0]["game_action"] == "mine"
    idle_rows = list(csv.reader(open(paths["idle_csv"], encoding="utf-8")))
    assert [r[0] for r in idle_rows[1:]] == ["vision", "game"]
    json.loads(paths["json"].read_text())


class FakeMod:
    """Stands in for the mod's status stream (TCP 4766)."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen()
        self.port = self.sock.getsockname()[1]
        self.conn = None
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        self.conn, _ = self.sock.accept()
        self.send({"type": "hello", "v": 1, "source": "gesturecraft-mod"})

    def send(self, msg):
        self.conn.sendall((json.dumps(msg) + "\n").encode())

    def close(self):
        if self.conn:
            self.conn.close()
        self.sock.close()


def _wait(cond, timeout=3.0):
    end = time.time() + timeout
    while not cond() and time.time() < end:
        time.sleep(0.01)
    return cond()


def test_status_listener_collects_actions():
    mod = FakeMod()
    with ModStatusListener(port=mod.port, retry_s=0.1) as lis:
        assert _wait(lambda: lis.connected and mod.conn is not None)
        assert not lis.game_ready
        mod.send({"type": "status", "vision": True, "enabled": True, "context": "looking_at_block",
                  "mapping": {"fist": "mine", "swipe_left": "hotbar_prev"}})
        mod.send({"type": "action", "t": 1.0, "phase": "tap", "gesture": "point", "action": "place"})
        assert _wait(lambda: lis.game_ready and lis.snapshot())
        assert lis.snapshot()[0]["action"] == "place"
        assert "looking_at_block" in lis.describe() and "fist>mine" in lis.describe()
    mod.close()


def test_status_listener_without_game():
    with socket.socket() as s:  # a port with nothing listening
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with ModStatusListener(port=port, retry_s=0.05) as lis:
        time.sleep(0.15)
        assert not lis.connected and "not connected" in lis.describe()


# --------------------------------------------------------------- CLI end to end
class _FakeTracker:
    def __init__(self, user):
        self.user = user

    def process(self, frame, ts_ms):
        return self.user.hands(frame)  # the "frame" is just its timestamp

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass


class _FakeSource:
    def __init__(self, t0=5000.0):
        self.t0 = t0

    def __iter__(self):
        t = self.t0
        while True:
            yield t, t
            t += 1 / FPS

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass


def test_cli_testmode_writes_report(tmp_path, monkeypatch, capsys):
    prof = Profile("tester", tmp_path)
    append_samples(prof.samples_path, synthetic_samples(12))
    assert cli.main(["train", "--profile", "tester", "--home", str(tmp_path)]) == 0

    made = {}

    class Recording(TestMode):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            made["tm"] = self
            made["user"] = SimUser(self, react_s=0.25)

    monkeypatch.setattr(testmode, "TestMode", Recording)
    monkeypatch.setattr(cli, "_tracker", lambda args: _FakeTracker(_LazyUser(made)))
    monkeypatch.setattr(cli, "_source", lambda args: _FakeSource())
    monkeypatch.setattr(time, "sleep", lambda s: None)
    rc = cli.main(["testmode", "--profile", "tester", "--home", str(tmp_path), "--no-preview", "--no-game",
                   "--repeats", "2", "--idle-seconds", "3", "--port", "0", "--max-hands", "1", "--seed", "1"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "| Gesture accuracy (%) | 70 or higher | 100.0 (6/6 trials) | yes |" in out
    assert "VISION ONLY" in out
    reports = list(prof.reports_dir.glob("*-testmode.md"))
    assert len(reports) == 1
    assert list(prof.reports_dir.glob("*-testmode-trials.csv"))


class _LazyUser:
    def __init__(self, made):
        self.made = made

    def hands(self, t):
        return self.made["user"].hands(t)


def test_lead_in_delays_first_prompt(pipe):
    tm = TestMode(["fist"], relax=1.0, idle_seconds=0, lead_in=3.0)
    assert tm.phase == "lead_in" and "Minecraft" in tm.prompt(0.0)[1]
    _drive(tm, pipe, SimUser(tm), t0=0.0)
    assert tm.trials[0].prompt_t == pytest.approx(4.0, abs=1 / FPS)
    assert tm.trials[0].correct


def test_abort_keeps_finished_trials(pipe):
    tm = TestMode(["fist", "point", "open_palm"], idle_seconds=10)
    user = SimUser(tm)
    t = 0.0
    while tm.index < 2:  # run until trial 3 has started
        tm.step(pipe.step(user.hands(t), t))
        t += 1 / FPS
    tm.abort(t)
    assert tm.done and len(tm.trials) == 2
    rep = summarize(tm)
    assert rep["accuracy"]["n"] == 2 and not rep["idle"]["measured"]
    assert "not measured (idle part skipped)" in to_markdown(rep)
