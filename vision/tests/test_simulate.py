"""The no-webcam simulator speaks the same protocol as `run`."""

import json
import socket

from gesturecraft_vision.server import GestureServer
from gesturecraft_vision.simulate import Simulator


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make(camera_hand="left"):
    sent = []
    clock = FakeClock()
    return Simulator(sent.append, camera_hand=camera_hand, clock=clock), sent, clock


def events(sent):
    return [m for m in sent if m["type"] == "event"]


def test_gesture_changes_send_end_then_start_before_the_frame():
    sim, sent, clock = make()
    sim.run_command("fist")
    clock.t += 0.5
    sim.run_command("point")
    ev = events(sent)
    assert [(e["event"], e["gesture"]) for e in ev] == [("start", "fist"), ("end", "fist"), ("start", "point")]
    assert ev[1]["held_ms"] == 500.0
    assert all(e["hand"] == "right" and e["role"] == "gestures" for e in ev)
    # each batch of events is followed by its frame
    assert sent[1]["type"] == "frame" and sent[1]["hands"]["right"]["gesture"] == "fist"
    assert sent[-1]["type"] == "frame"


def test_frames_carry_held_ms_and_look():
    sim, sent, clock = make()
    sim.run_command("palm")
    sim.run_command("look 0.3 -0.2")
    clock.t += 1.2
    sim.frame()
    f = sent[-1]
    assert f["hands"]["right"]["gesture"] == "open_palm"
    assert f["hands"]["right"]["held_ms"] == 1200.0
    assert f["hands"]["left"]["role"] == "camera"
    assert f["look"] == [0.3, -0.2]
    assert f["gesture"] == "open_palm" and f["hand"]["side"] == "right"


def test_rest_ends_without_starting_and_neutral_is_silent():
    sim, sent, _ = make()
    sim.run_command("rest")
    assert events(sent) == []
    sim.run_command("fist")
    sim.run_command(".")
    assert [e["event"] for e in events(sent)] == ["start", "end"]


def test_camera_hand_swipe_hide_and_hold():
    sim, sent, clock = make()
    sim.run_command("cam fist")
    sim.run_command("swipe left")
    slept = []
    sim.run_command("hold fist 1.5", sleep=lambda s: (slept.append(s), setattr(clock, "t", clock.t + s)))
    sim.run_command("hide left")
    sim.frame()
    ev = events(sent)
    assert ev[0] == {**ev[0], "event": "start", "gesture": "fist", "hand": "left", "role": "camera"}
    assert ev[1]["event"] == "swipe" and ev[1]["direction"] == "left" and ev[1]["hand"] == "right"
    assert slept == [1.5]
    assert ev[3]["event"] == "end" and ev[3]["held_ms"] == 1500.0
    assert sent[-1]["hands"]["left"] is None and sent[-1]["look"] is None


def test_no_camera_hand_mode():
    sim, sent, _ = make("none")
    sim.run_command("left fist")
    assert events(sent)[0]["role"] == "gestures"
    try:
        sim.run_command("look 1 0")
        raise AssertionError("expected an error")
    except ValueError:
        pass


def test_streams_over_the_socket():
    with GestureServer("127.0.0.1", 0, {"profile": "simulator"}) as server:
        sim = Simulator(server.send)
        with socket.create_connection(("127.0.0.1", server.port), timeout=3) as s, s.makefile("r") as fh:
            hello = json.loads(fh.readline())
            assert hello["type"] == "hello" and hello["v"] == 2
            import time
            deadline = time.time() + 2
            while server.client_count == 0 and time.time() < deadline:
                time.sleep(0.01)
            sim.run_command("fist")
            msg = json.loads(fh.readline())
            assert msg["type"] == "event" and msg["gesture"] == "fist"
            assert json.loads(fh.readline())["type"] == "frame"
