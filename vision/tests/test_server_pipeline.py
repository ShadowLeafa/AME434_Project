import json
import socket
import time

import numpy as np

from gesturecraft_vision.classifier import GestureClassifier
from gesturecraft_vision.dataset import to_xy
from gesturecraft_vision.pipeline import GesturePipeline, event_messages, frame_message
from gesturecraft_vision.server import PROTOCOL_VERSION, GestureServer
from gesturecraft_vision.synthetic import POSES, hand_landmarks
from gesturecraft_vision.temporal import GestureStabilizer
from gesturecraft_vision.tracker import HandObservation


def _read_line(fh):
    return json.loads(fh.readline())


def test_server_broadcasts_to_clients():
    with GestureServer(port=0, hello={"gestures": ["fist"]}) as server:
        clients = [socket.create_connection(("127.0.0.1", server.port), timeout=2) for _ in range(2)]
        files = [c.makefile("r", encoding="utf-8") for c in clients]
        for f in files:
            hello = _read_line(f)
            assert hello == {"type": "hello", "v": PROTOCOL_VERSION, "gestures": ["fist"]}
        deadline = time.time() + 2
        while server.client_count < 2 and time.time() < deadline:
            time.sleep(0.01)
        server.send({"type": "event", "event": "start", "gesture": "fist"})
        for f in files:
            assert _read_line(f)["gesture"] == "fist"
        for c in clients:
            c.close()


def test_disconnected_client_is_dropped():
    with GestureServer(port=0) as server:
        c = socket.create_connection(("127.0.0.1", server.port), timeout=2)
        c.makefile("r").readline()
        deadline = time.time() + 2
        while server.client_count < 1 and time.time() < deadline:
            time.sleep(0.01)
        c.close()
        for _ in range(50):  # send until the OS reports the broken pipe
            server.send({"type": "frame"})
            if server.client_count == 0:
                break
            time.sleep(0.01)
        assert server.client_count == 0


def _hand(pose, rng):
    # MediaPipe labels the user's right hand "Left" in a mirrored image (see hands.py).
    return HandObservation(hand_landmarks(POSES[pose], rng), "Left", 0.99)


def test_pipeline_events_and_messages(samples):
    clf = GestureClassifier().fit(*to_xy(samples))
    pipe = GesturePipeline(clf, GestureStabilizer(min_frames=3, release_frames=2), neutral_palm=(0.5, 0.5))
    rng = np.random.default_rng(1)
    events = []
    t = 100.0
    script = ["neutral"] * 5 + ["fist"] * 10 + [None] * 4
    for i, pose in enumerate(script):
        hands = [_hand(pose, rng)] if pose else []
        res = pipe.step(hands, t + i / 30)
        events += event_messages(res, i)
        msg = frame_message(res, i, 12.3)
        json.dumps(msg)  # must be serialisable
        if pose:
            assert msg["hand"]["side"] == "right" and msg["hand"]["handedness"] == "Left"
            assert len(msg["hand"]["offset"]) == 2
        else:
            assert msg["hand"] is None
    names = [(e["event"], e["gesture"]) for e in events]
    assert names == [("start", "fist"), ("end", "fist")]
    assert events[1]["held_ms"] > 0
    assert res.gesture == "none"
