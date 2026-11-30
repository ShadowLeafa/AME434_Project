import json

import numpy as np
import pytest

from gesturecraft_vision import camera, cli


@pytest.fixture(autouse=True)
def _reset_preview():
    yield
    camera.configure_preview(1.0)
    camera._preview.text.clear()


def _frame():
    return np.full((480, 640, 3), 90, np.uint8)


def test_full_size_preview_draws_text_where_it_always_was():
    import cv2

    frame = _frame()
    camera.put_text(frame, "Lighting check", 1, (0, 220, 255), 0.55)
    assert frame.max() == 90  # text waits for show(), so it can be drawn at the window's size
    items = camera._preview.text.pop(id(frame))
    img = camera.render(frame, 1.0, items)

    expected = _frame()
    y = 30 + 1 * int(32 * 0.55 / 0.7)
    cv2.putText(expected, "Lighting check", (12, y), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 4, cv2.LINE_AA)
    cv2.putText(expected, "Lighting check", (12, y), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 220, 255), 2, cv2.LINE_AA)
    assert np.array_equal(img, expected)


def test_small_preview_keeps_text_readable_and_inside_the_window():
    import cv2

    long = "LEFT (camera): neutral 1.2s  raw open_palm  look +0.12,-0.03"
    frame = _frame()
    camera.put_text(frame, long, 0, scale=0.55)
    img = camera.render(frame, 0.5, camera._preview.text.pop(id(frame)))
    assert img.shape == (240, 320, 3)
    fs = camera.text_scale(0.55, 0.5)
    assert fs == pytest.approx(camera.MIN_FONT)  # not 0.275: shrinking the picture does not shrink text below this
    lines = camera._wrap(long, fs, 320 - 2 * 6)
    assert len(lines) == 2 and " ".join(lines).split() == long.split()
    assert all(cv2.getTextSize(l, cv2.FONT_HERSHEY_SIMPLEX, fs, 2)[0][0] <= 308 for l in lines)
    # bigger windows scale text up with the picture
    assert camera.text_scale(0.55, 1.5) == pytest.approx(0.825)
    # text already smaller than the minimum is not enlarged
    assert camera.text_scale(0.3, 0.5) == pytest.approx(0.3)


def test_labels_follow_the_picture_when_it_shrinks():
    frame = _frame()
    camera.put_label(frame, "L", (200, 300), (0, 220, 255), 1.2)
    img = camera.render(frame, 0.5, camera._preview.text.pop(id(frame)))
    ys, xs = np.nonzero((img != 90).any(axis=2))
    assert 95 <= xs.min() <= 105 and 140 <= ys.max() <= 155


def test_text_for_frames_never_shown_does_not_pile_up():
    for _ in range(20):
        camera.put_text(_frame(), "x")
    assert len(camera._preview.text) <= 4


@pytest.mark.parametrize("corner,expected", [
    ("top-left", (8, 8)),
    ("top-right", (1920 - 320 - 16 - 8, 8)),
    ("bottom-left", (8, 1040 - 240 - 40 - 8)),
    ("bottom-right", (1920 - 320 - 16 - 8, 1040 - 240 - 40 - 8)),
])
def test_corner_positions_stay_on_screen_above_the_taskbar(corner, expected):
    assert camera.corner_position(corner, (320, 240), (0, 0, 1920, 1040)) == expected


def test_scale_is_clamped_and_corner_checked():
    camera.configure_preview(0.01)
    assert camera.preview_scale() == camera.MIN_SCALE
    camera.configure_preview(9)
    assert camera.preview_scale() == camera.MAX_SCALE
    with pytest.raises(ValueError):
        camera.configure_preview(1.0, "middle")


def _args(tmp_path, *extra):
    return cli.build_parser().parse_args(["check", "--home", str(tmp_path), *extra])


def test_preview_flags_are_remembered_for_next_time(tmp_path):
    cli._configure_preview(_args(tmp_path, "--preview-scale", "0.5", "--preview-corner", "bottom-right"))
    assert camera.preview_scale() == 0.5 and camera._preview.corner == "bottom-right"
    assert json.loads((tmp_path / "preview.json").read_text()) == {"scale": 0.5, "corner": "bottom-right"}

    camera.configure_preview(1.0)
    cli._configure_preview(_args(tmp_path))  # no flags: last used size and corner
    assert camera.preview_scale() == 0.5 and camera._preview.corner == "bottom-right"

    camera._preview.on_change(0.62)  # + / - or dragging the window edge
    cli._configure_preview(_args(tmp_path, "--preview-corner", "none"))
    assert camera.preview_scale() == 0.62 and camera._preview.corner is None
    assert json.loads((tmp_path / "preview.json").read_text()) == {"scale": 0.62, "corner": None}


def test_no_preview_leaves_preview_settings_alone(tmp_path):
    cli._configure_preview(_args(tmp_path, "--no-preview", "--preview-scale", "0.5"))
    assert not (tmp_path / "preview.json").exists()
    assert camera.preview_scale() == 1.0
