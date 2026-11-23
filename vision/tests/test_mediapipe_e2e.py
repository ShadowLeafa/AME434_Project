"""End-to-end runs with the real MediaPipe model (skipped if it cannot load).

A generated video stands in for the webcam, so these check the full loop
(capture -> tracker -> classifier -> socket) rather than recognition quality.
"""
import json
import socket
import threading
import time

import numpy as np
import pytest

from gesturecraft_vision import cli
from gesturecraft_vision.dataset import Profile, append_samples

from .conftest import synthetic_samples

cv2 = pytest.importorskip("cv2")
pytest.importorskip("mediapipe")


@pytest.fixture(scope="module")
def tracker():
    from gesturecraft_vision.tracker import HandTracker

    try:
        t = HandTracker()
    except Exception as e:  # no network for the model download, missing libEGL, ...
        pytest.skip(f"MediaPipe hand tracker unavailable: {e}")
    yield t
    t.close()


@pytest.fixture
def video(tmp_path):
    path = tmp_path / "blank.avi"
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 30, (640, 480))
    for i in range(240):
        w.write(np.full((480, 640, 3), 100 + (i % 20), dtype=np.uint8))
    w.release()
    return path


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_tracker_on_blank_frame(tracker):
    blank = np.full((480, 640, 3), 120, dtype=np.uint8)
    assert tracker.process(blank, 1000) == []
    tracker.process(blank, 1000)  # repeated timestamp must not raise


def test_run_streams_over_socket(tracker, video, tmp_path):
    Profile("p", tmp_path)
    append_samples(Profile("p", tmp_path).samples_path, synthetic_samples(10))
    port = _free_port()
    args = ["run", "--profile", "p", "--home", str(tmp_path), "--camera", str(video),
            "--no-preview", "--port", str(port)]
    th = threading.Thread(target=cli.main, args=(args,), daemon=True)
    th.start()
    msgs = []
    deadline = time.time() + 30
    sock = None
    while sock is None and time.time() < deadline:
        try:
            sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        except OSError:
            time.sleep(0.05)
    assert sock is not None
    with sock, sock.makefile("r", encoding="utf-8") as fh:
        for line in fh:
            msgs.append(json.loads(line))
            if len(msgs) >= 5:
                break
    th.join(timeout=30)
    assert msgs[0]["type"] == "hello" and "fist" in msgs[0]["gestures"]
    frames = [m for m in msgs if m["type"] == "frame"]
    assert frames and frames[0]["gesture"] == "none" and frames[0]["hand"] is None


def test_benchmark_on_video(tracker, video, capsys):
    assert cli.main(["benchmark", "--camera", str(video), "--no-preview", "--frames", "30",
                     "--home", "/nonexistent-gc-home"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["frames"] == 30 and out["tracking"]["n"] == 30


def test_open_with_timeout_returns_none_when_open_hangs():
    from gesturecraft_vision.camera import _open_with_timeout

    assert _open_with_timeout(lambda: time.sleep(5), 0.2) is None
    assert _open_with_timeout(lambda: 42, 1) == 42


def test_missing_camera_fails_cleanly(capsys):
    rc = cli.main(["check", "--camera", "7", "--no-preview", "--camera-timeout", "2", "--seconds", "1"])
    assert rc == 2
    assert "Could not open camera 7" in capsys.readouterr().err
