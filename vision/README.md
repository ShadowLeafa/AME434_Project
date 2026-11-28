# GestureCraft: vision & ML

Webcam → MediaPipe hand landmarks → k-NN gesture classifier (trained on the
user's own samples) → gesture stream on a local socket. CPU only; the GPU is
left for Minecraft.

```
webcam (OpenCV, 640x480, mirrored)
  └─ HandTracker        MediaPipe HandLandmarker, 21 landmarks/hand      tracker.py
      └─ features        wrist-centred, palm-scaled coords + finger curls features.py
          └─ k-NN        scikit-learn, rejects unknown poses as "none"    classifier.py
              └─ debounce + thumb-swipe detection                        temporal.py
                  └─ TCP JSON lines on 127.0.0.1:4765                    server.py
                      └─ context resolver / Fabric mod  (not in this folder)
```

The message format for the game side is in [docs/INTERFACE.md](docs/INTERFACE.md).

## Setup

Python 3.9–3.12 recommended (MediaPipe wheels). From this folder:

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[test]"
```

The MediaPipe hand model (~8 MB) is downloaded to `~/.cache/gesturecraft/`
on first run. On headless Linux you may need `libegl1` and `libgles2`.

## Using it

```bash
gesturecraft-vision check                    # lighting / camera check, flags poor conditions
gesturecraft-vision calibrate                # record fist, point, open_palm, neutral (20 samples each)
gesturecraft-vision run                      # live recognition + socket stream, with preview window
gesturecraft-vision listen --events          # in another terminal: see what the game receives
```

Calibration runs **3 rounds**. Each round goes through every gesture and asks
for your hand in a different place: middle of the screen, closer and turned
slightly, then farther away and to the side. For each gesture, make it your
own way (a partial fist is fine), press SPACE, and move your hand a little
while it records **30 samples** (3 s). That is 90 samples per gesture from
varied positions, in about 2 minutes. At the end it reports accuracy on
each round using a model trained on the other rounds, which is a fair
preview of live accuracy, and names any gesture below 90%.

Options: `--rounds 5` / `--samples 40` for more data, `--rounds 1` for a
quick setup, `--gestures fist,wrist_tilt,neutral` for other gestures,
`--profile alice` to keep users separate, and `--replace` to start over.
Without `--replace`, each run **adds** to your earlier recordings, so
running calibrate again is the easy way to add more samples. Training keeps
at most 400 samples per gesture (`--max-per-class`), thinned evenly across
all recordings, so recognition stays fast. Profiles live in `~/.gesturecraft/<profile>/`.

**Two hands.** Up to two hands are tracked. By default the **left hand
controls the camera** (its palm offset is sent as `look`) and the **right
hand makes gestures**; both hands are still classified, so two-hand combos
are possible. Change with `--camera-hand right` or `--camera-hand none` (both
hands do gestures), saved by `calibrate`. Use `--max-hands 1` for one-hand
mode. During `neutral` calibration, rest both hands where you will hold them;
each hand's rest spot becomes its centre for look control. Run `check` first:
it draws **L / R** on your hands. If they are backwards, add `--swap-hands`.

Always include `neutral` (a relaxed hand). It gives the classifier somewhere
to put idle hands, which keeps false activations down.

Recalibrate if you change camera or resolution: landmark coordinates depend on
the image's aspect ratio.

## Accuracy testing

Targets from the proposal: **≥ 90 % gesture accuracy**, **< 1 false
activation per 5 min idle**, **< 150 ms** gesture → action (vision is one part
of that budget).

| command | what it measures |
|---|---|
| `gesturecraft-vision test --repeats 5` | Guided live test. Prompts each gesture in random order, scores the debounced gesture in a 1 s window. Reports trial and frame accuracy, confusion matrix, processing latency, time-to-recognize. Also saves the labelled frames for holdout tests. |
| `gesturecraft-vision idle-test --minutes 5` | Run while *not* gesturing (talking, resting, typing). Counts gesture starts and swipes, reports per-5-minute rate. |
| `gesturecraft-vision evaluate` | Offline k-fold cross-validation on the calibration recordings (optimistic; frames are near-duplicates). |
| `gesturecraft-vision evaluate --method session` | Leave-one-session-out across several calibration sessions (e.g. different days or lighting). Closer to real use. |
| `gesturecraft-vision evaluate --method holdout --test ~/.gesturecraft/default/reports/test-*.jsonl` | Train on calibration, test on frames recorded during a live test. |
| `gesturecraft-vision benchmark --frames 300` | Per-frame tracking and classification latency, FPS, CPU use. |

Reports are written as Markdown + JSON to `~/.gesturecraft/<profile>/reports/`,
ready for the analysis in the evaluation section.

Tuning knobs (all commands): `--k` neighbours, `--reject` (lower = stricter,
fewer false activations), and for live commands `--min-frames` (debounce
length) and `--min-confidence`.

## Tests

```bash
pytest
```

Unit tests use synthetic hand landmarks plus landmarks MediaPipe extracted
from real photos (`tests/fixtures/`). `tests/test_mediapipe_e2e.py` runs the
real model on a generated video and is skipped if the model cannot load.

## Status / not done here

- Walking by leaning forward needs body pose tracking. Not implemented.
- Stretch goals (screen vision, voice backup) are not started.
- No real-user accuracy numbers yet: run `calibrate`, `test` and `idle-test`
  with real users to fill in the evaluation.
