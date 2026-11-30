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

**Resting-position outlines.** The `run` and `testmode` preview draws a
faint outline of each hand in its calibrated resting pose and spot (from your
own `neutral` samples), so you can always find "centre" again. The camera
hand's outline has two rings: the small one is the look dead zone, the big
one is full turning speed, and an arrow shows which way you are turning.
An outline turns **green** when that hand is back at rest. If you sit
differently or the view keeps drifting, hold your hands where they are
comfortable and press **C** in the preview: that becomes the new resting
spot and is saved to the profile. `--no-outline` hides the outlines. The
rings use the mod's default dead zone; if you changed `look.dead_zone` or
`look.full_speed_at` in the game's settings.json, pass the same values with
`--look-dead-zone` / `--look-full-speed`. With `--no-preview` there is no
window, so no outlines and no C key; the game's own look indicator (bottom
right) still shows where the camera hand is.

**Preview size.** To keep the preview out of the way while playing, make it
smaller and park it in a corner:

```bash
python -m gesturecraft_vision run --preview-scale 0.5 --preview-corner top-right
```

Top right keeps it clear of the mod's HUD (top left) and look indicator
(bottom right). `--preview-scale` is a fraction of 640x480 (0.25 to 2; 0.5 gives 320x240).
You can also press **+** / **-** in the preview, or drag the window's edge.
The text stays readable at small sizes (it is drawn at the window's size, not
shrunk with the picture). The size and corner are remembered in
`~/.gesturecraft/preview.json` for every command and profile, so you only
pass them once; `--preview-corner none` turns the corner placement off. The
preview stays on top of other windows; if Minecraft hides it in fullscreen
(F11), play in a maximised window instead.

Always include `neutral` (a relaxed hand). It gives the classifier somewhere
to put idle hands, which keeps false activations down.

Recalibrate if you change camera or resolution: landmark coordinates depend on
the image's aspect ratio.

## Testing mode (fills in the evaluation table)

| Metric | Target |
|---|---|
| Gesture accuracy (%) | 70 or higher |
| Input latency (ms) | 300 or less |
| False activations (per min) | 5 or less |
| User study task success | 4/6 actions completed (user study, not this tool) |

`gesturecraft-vision testmode` measures the first three in one run, with
the real game in the loop:

1. Start Minecraft with the mod, open a test world (creative, flat) and
   stand looking at a block. Do **not** start `gesturecraft-vision run`:
   testing mode streams the gestures to the mod itself.
2. `gesturecraft-vision testmode` (add `--swipes` to test thumb swipes too).
   The preview shows whether the game is connected and what each gesture
   does right now. Press SPACE, then click back into Minecraft during the
   3 s countdown.
3. Make each gesture shown on the preview (5 times each, random order). The
   mod really presses the keys, so you will mine, place and jump.
4. The last 60 s are the idle part: keep playing (look around, rest, talk)
   **without** gestures. Anything that still fires is a false activation.

About 2 minutes for 3 gestures. At the end it prints the table with the
Result column filled in, and writes to `~/.gesturecraft/<profile>/reports/`:

| file | contents |
|---|---|
| `<time>-testmode.md` | results table, accuracy per gesture, confusion matrix, latency breakdown |
| `<time>-testmode-trials.csv` | one row per trial: prompted, recognized, correct, latencies, game action and context |
| `<time>-testmode-idle.csv` | every activation in the idle part (vision events and game actions) |
| `<time>-testmode.json` | everything above, for analysis |

How it measures:

- **Accuracy**: a trial is correct when the most common debounced gesture
  in its 1 s scoring window (after 1.5 s to form the gesture) is the one
  prompted. A missed or unrecognized gesture counts as wrong.
- **Input latency**: from the *onset* (the first camera frame after the
  prompt in which the classifier already sees the prompted gesture) to the
  mod pressing the key, read from the mod's status stream on port 4766
  (`mod/docs/STATUS.md`). It includes debouncing, tracking, classification,
  the socket and waiting for the next game tick. The table reports the mean;
  the report also has median, p95, the vision share and the mod's own
  figure. It does not include the hand's movement or the camera's own
  buffering before OpenCV gets the frame (often 30 to 60 ms).
- **False activations per minute**: gesture actions the game performed
  during the idle part, divided by its length in minutes.

If the game is not connected, the run still works but latency stops at the
vision process and false activations are counted from vision events; the
table says so. Without Minecraft you can put the resolver in the loop with
the dry run, which publishes the same status stream:
`cd mod && gradlew -p core run --args="--state block"`.

Useful options: `--repeats 10`, `--gestures fist,point`, `--idle-seconds 300`
(0 skips it), `--min-frames 3` to try a shorter debounce, `--no-preview`
(prompts in the terminal), `--profile alice` for each study participant.
Check that `game_context` in the trials CSV is the context you meant to
test; `menu` means Minecraft was paused or not focused.

## Other accuracy tools

| command | what it measures |
|---|---|
| `gesturecraft-vision test --repeats 5` | Guided live test. Prompts each gesture in random order, scores the debounced gesture in a 1 s window. Reports trial and frame accuracy, confusion matrix, processing latency, time-to-recognize. Also saves the labelled frames for holdout tests. |
| `gesturecraft-vision idle-test --minutes 5` | Run while *not* gesturing (talking, resting, typing). Counts gesture starts and swipes, reports the rate per minute. Vision only, no game. |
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
- No real-user accuracy numbers yet: run `calibrate` then `testmode` with
  real users to fill in the evaluation.
