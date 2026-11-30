"""Command-line entry point: ``gesturecraft-vision <command>``.

Commands
  check       camera + lighting check (flags poor conditions)
  calibrate   record your own samples for each gesture and train the model
  train       retrain the model from recorded samples
  run         live recognition; streams gestures to the game on a local socket
  test        guided live accuracy test (prompts gestures, scores them)
  idle-test   counts false activations while you are not gesturing
  testmode    testing mode: accuracy, gesture -> game latency and false activations in one run
  evaluate    offline accuracy from recorded samples (k-fold / cross-session / holdout)
  benchmark   per-frame latency of hand tracking + classification
  listen      print the socket stream (debug client for the game side)
  simulate    fake gesture stream from typed commands (test the mod without a webcam)
"""

from __future__ import annotations

import argparse
import json
import random
import socket
import sys
import time
from collections import Counter
from pathlib import Path
from typing import List, Optional

import numpy as np

from .classifier import NEUTRAL_LABEL, NONE_LABEL, GestureClassifier
from .dataset import Profile, Sample, append_samples, load_samples, to_xy
from .camera import CORNERS
from .server import DEFAULT_HOST, DEFAULT_PORT, PROTOCOL_VERSION

DEFAULT_GESTURES = ["fist", "point", "open_palm", NEUTRAL_LABEL]

WINDOW = "GestureCraft vision"
GREEN, YELLOW, RED, WHITE, BLUE = (80, 220, 80), (0, 220, 255), (60, 60, 255), (255, 255, 255), (255, 160, 60)


# --------------------------------------------------------------------- helpers
def _profile(args) -> Profile:
    return Profile(args.profile, Path(args.home) if args.home else None)


def _train(profile: Profile, settings: dict, k: int, reject: float, max_per_class: int = 400) -> GestureClassifier:
    samples = load_samples(profile.samples_path)
    if not samples:
        raise SystemExit(f"No samples in {profile.samples_path}. Run `gesturecraft-vision calibrate` first.")
    X, y = to_xy(samples, settings["mirror_left"], settings["rotate"])
    clf = GestureClassifier(k=k, reject_factor=reject, max_per_class=max_per_class).fit(X, y)
    clf.save(profile.model_path, extra={"profile": profile.name})
    return clf


def _load_model(profile: Profile, settings: dict) -> GestureClassifier:
    if profile.model_path.exists():
        return GestureClassifier.load(profile.model_path)
    return _train(profile, settings, 5, 2.0)


def _tracker(args):
    from .tracker import HandTracker

    print("Loading hand-tracking model...", file=sys.stderr, flush=True)
    tracker = HandTracker(args.model, num_hands=args.max_hands, min_detection_confidence=args.min_detection)
    print("Hand-tracking model ready.", file=sys.stderr, flush=True)
    return tracker


def _preview_prefs_path(args) -> Path:
    """Preview size / corner, shared by all profiles on this computer."""
    return _profile(args).dir.parent / "preview.json"


def _load_preview_prefs(args) -> dict:
    try:
        return json.loads(_preview_prefs_path(args).read_text())
    except (OSError, ValueError):
        return {}


def _save_preview_prefs(args, **changes) -> None:
    prefs = _load_preview_prefs(args)
    prefs.update(changes)
    path = _preview_prefs_path(args)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(prefs, indent=2))


def _configure_preview(args) -> None:
    """Preview window size and corner: flags win, else the last ones used (saved in preview.json)."""
    from .camera import clamp_scale, configure_preview

    if getattr(args, "no_preview", True):
        return
    prefs = _load_preview_prefs(args)
    given = {}
    if getattr(args, "preview_scale", None) is not None:
        given["scale"] = clamp_scale(args.preview_scale)
    if getattr(args, "preview_corner", None) is not None:
        given["corner"] = None if args.preview_corner == "none" else args.preview_corner
    if given:
        try:
            _save_preview_prefs(args, **given)
        except OSError:
            pass
    prefs.update(given)
    try:
        scale = clamp_scale(float(prefs.get("scale", 1.0)))
    except (TypeError, ValueError):
        scale = 1.0
    corner = prefs.get("corner")

    def remember(new_scale):  # + / - or dragging the window edge
        _save_preview_prefs(args, scale=new_scale)

    configure_preview(scale, corner if corner in CORNERS else None, remember)


def _source(args):
    from .camera import FrameSource, parse_source

    _configure_preview(args)
    return FrameSource(parse_source(str(args.camera)), mirror=not args.no_mirror, timeout=args.camera_timeout)


def _assigner(args):
    from .hands import HandAssigner

    return HandAssigner(mirrored=not args.no_mirror, swap=args.swap_hands)


def _roles(args, settings: dict) -> dict:
    from .pipeline import roles_for

    if args.max_hands < 2:
        return roles_for("none")  # one tracked hand: whichever hand it is does gestures
    return roles_for(args.camera_hand or settings.get("camera_hand", "left"))


def _pipeline(args, clf: GestureClassifier, settings: dict):
    from .pipeline import GesturePipeline
    from .temporal import GestureStabilizer, SwipeDetector

    return GesturePipeline(
        clf,
        GestureStabilizer(args.min_frames, args.min_confidence),
        None if args.no_swipe else SwipeDetector(),
        settings["neutral_palm"],
        settings["mirror_left"],
        settings["rotate"],
        roles=_roles(args, settings),
        neutral_palms={"left": settings.get("neutral_palm_left"), "right": settings.get("neutral_palm_right")},
        assigner=_assigner(args),
    )


def _sample(hand, label: str, session: str, t: float) -> Sample:
    return Sample(label, hand.landmarks.tolist(), hand.handedness, session, round(t, 3))


def _rest_guide(args, profile: Profile, pipe, settings: dict):
    """Resting-position outlines for the preview, or None with --no-preview / --no-outline."""
    if getattr(args, "no_preview", False) or getattr(args, "no_outline", False):
        return None
    from .rest import guide_for

    try:
        samples = load_samples(profile.samples_path) if profile.samples_path.exists() else []
    except (OSError, ValueError):
        samples = []
    return guide_for(pipe, samples, settings, args.look_dead_zone, args.look_full_speed)


def _recentre(pipe, res, profile: Profile, settings: dict) -> List[str]:
    """Make every visible hand's current palm position its new resting spot, and save it."""
    done = []
    for side, r in res.hands.items():
        if r.hand is None:
            continue
        palm = [round(float(v), 4) for v in r.hand.palm_center]
        pipe.recentre(side, palm)
        settings[f"neutral_palm_{side}"] = palm
        if r.role != "camera":
            settings["neutral_palm"] = palm
        done.append(side)
    if done:
        profile.save_settings(settings)
    return done


def _overlay(frame, res, extra: Optional[List[str]] = None, guide=None) -> None:
    from .camera import put_text
    from .tracker import draw_hand

    if guide is not None:
        guide.draw(frame, res.hands)  # under the live hands, so they stay on top
    row = 0
    for side in ("left", "right"):
        r = res.hands.get(side)
        if r is None:
            continue
        name = f"{side.upper()} ({r.role})"
        if r.hand is None:
            put_text(frame, f"{name}: -", row, WHITE, 0.55)
        else:
            active = r.gesture not in (NONE_LABEL, NEUTRAL_LABEL)
            draw_hand(frame, r.hand, GREEN if active else (BLUE if r.role == "camera" else WHITE))
            _label_hand(frame, r.hand, side[0].upper())
            raw = r.prediction.label if r.prediction else NONE_LABEL
            text = f"{name}: {r.gesture} {r.held_ms / 1000:.1f}s  raw {raw}"
            if r.role == "camera":
                text += f"  look {r.offset[0]:+.2f},{r.offset[1]:+.2f}"
            put_text(frame, text, row, GREEN if active else WHITE, 0.55)
        row += 1
    for i, line in enumerate(extra or []):
        put_text(frame, line, row + i, YELLOW, 0.6)


def _label_hand(frame, hand, text: str) -> None:
    """Big L / R letter at the wrist, so the user can confirm left/right."""
    from .camera import put_label

    h, w = frame.shape[:2]
    x, y = int(hand.landmarks[0, 0] * w), int(hand.landmarks[0, 1] * h)
    put_label(frame, text, (x - 12, y + 40), YELLOW, 1.2)


# -------------------------------------------------------------------- commands
def cmd_check(args) -> int:
    from .camera import brightness, put_text, show

    seen, frames, lum = 0, 0, []
    side_frames = {"left": 0, "right": 0}
    assigner = _assigner(args)
    t_start = time.time()
    with _tracker(args) as tracker, _source(args) as src:
        print(f"Checking camera for {args.seconds:.0f}s. Hold your hand(s) up in view...")
        for frame, t in src:
            hands = tracker.process(frame, t * 1000)
            frames += 1
            seen += bool(hands)
            lum.append(brightness(frame))
            sides = assigner.assign(hands)
            for side, h in sides.items():
                side_frames[side] += h is not None
            if not args.no_preview:
                from .tracker import draw_hand

                for side, h in sides.items():
                    if h is not None:
                        draw_hand(frame, h)
                        _label_hand(frame, h, side[0].upper())
                put_text(frame, "Lighting check: hold your hand(s) in view", 0, YELLOW)
                put_text(frame, "L/R should match your real left/right hand", 1, YELLOW, 0.55)
                if show(WINDOW, frame) in (27, ord("q")):
                    break
            if time.time() - t_start > args.seconds:
                break
    elapsed = max(time.time() - t_start, 1e-6)
    result = {
        "fps": round(frames / elapsed, 1),
        "brightness": round(float(np.mean(lum)) if lum else 0.0, 1),
        "hand_detected": round(seen / frames, 3) if frames else 0.0,
        "left_hand_seen": round(side_frames["left"] / frames, 3) if frames else 0.0,
        "right_hand_seen": round(side_frames["right"] / frames, 3) if frames else 0.0,
        "warnings": [],
    }
    if result["brightness"] < 60:
        result["warnings"].append("Image is dark. Add light in front of you.")
    if result["brightness"] > 200:
        result["warnings"].append("Image is very bright. Avoid a window or lamp behind you.")
    if result["hand_detected"] < 0.8:
        result["warnings"].append("Hand was not reliably detected. Move into view, add light, or simplify the background.")
    if result["fps"] < 15:
        result["warnings"].append("Low frame rate. Close other camera apps or lower the resolution.")
    print(json.dumps(result, indent=2))
    print("OK: conditions look good." if not result["warnings"] else "Check the warnings above.")
    print("If the L/R labels were on the wrong hands, add --swap-hands to every command.")
    return 0 if not result["warnings"] else 1


# Each calibration round asks for the hand in a different place, so the model
# sees the gesture at several positions, distances and angles.
ROUND_HINTS = [
    "hand in the middle of the screen, at your normal distance",
    "hand a little CLOSER to the camera and turned slightly",
    "hand a little FARTHER away, off to the side",
    "hand higher or lower than before, wrist tilted a bit",
    "anywhere you like, moving slowly",
]


def _record_gesture(tracker, src, assigner, gesture: str, sides: List[str], n: int, interval: float,
                    session: str, preview: bool, hint: str = "", progress: str = "",
                    min_score: float = 0.5):
    """Prompt for one gesture, then capture ``n`` frames from the given hands.

    Returns samples (one per recorded hand per frame), or None if aborted.
    """
    from .camera import put_text, show
    from .tracker import draw_hand

    who = "both hands" if len(sides) == 2 else f"your {sides[0].upper()} hand"
    if gesture == NEUTRAL_LABEL:
        how = "Rest " + who + " where you will hold them while playing."
    else:
        how = f"Show it with {who}, your own way."
    if hint and gesture != NEUTRAL_LABEL:
        how += f" Keep your {hint}."
    print(f"\n== {progress}{gesture} ==  {how} "
          + ("Press SPACE to start recording." if preview else "Recording starts in 3 s."))
    ready_until = None if preview else time.time() + 3.0
    samples: List[Sample] = []
    frames = 0
    last = 0.0
    assigner.reset()
    for frame, t in src:
        by_side = assigner.assign(tracker.process(frame, t * 1000))
        wanted = {side: h for side, h in by_side.items()
                  if h is not None and side in sides and h.score >= min_score}
        recording = ready_until is not None and time.time() >= ready_until
        if recording and wanted and t - last >= interval:
            for side, h in wanted.items():
                sample = _sample(h, gesture, session, t)
                # Store the resolved side as handedness so training mirrors the same
                # hand the live pipeline mirrors; keep MediaPipe's own label too.
                sample.meta.update(side=side, mediapipe_label=h.handedness)
                sample.handedness = side.capitalize()
                samples.append(sample)
            frames += 1
            last = t
        if preview:
            for side, h in by_side.items():
                if h is not None:
                    used = side in sides
                    draw_hand(frame, h, (GREEN if recording else WHITE) if used else (90, 90, 90))
                    _label_hand(frame, h, side[0].upper())
            put_text(frame, f"{progress}{gesture}  ({who})", 0, GREEN)
            if hint and gesture != NEUTRAL_LABEL:
                put_text(frame, hint, 2, YELLOW, 0.55)
            if recording:
                put_text(frame, f"Recording {frames}/{n}  (move your hand a little)", 1, RED)
            else:
                put_text(frame, "SPACE = start   S = skip   Q = quit", 1, YELLOW)
            key = show(WINDOW, frame)
            if key in (27, ord("q")):
                return None
            if key == ord("s"):
                return []
            if key == ord(" ") and ready_until is None:
                ready_until = time.time() + 0.5
        if frames >= n:
            print(f"   recorded {n} frames ({len(samples)} hand samples)")
            return samples
    return None


def cmd_calibrate(args) -> int:
    from .evaluate import cross_validate
    from .pipeline import GESTURES
    from .tracker import HandObservation

    profile = _profile(args)
    settings = profile.load_settings()
    if args.camera_hand:
        settings["camera_hand"] = args.camera_hand
    roles = _roles(args, settings)
    gesture_sides = [s for s in ("left", "right") if roles[s] == GESTURES]
    gestures = [g.strip() for g in args.gestures.split(",") if g.strip()]
    if NONE_LABEL in gestures:
        raise SystemExit(f"'{NONE_LABEL}' is reserved")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    started = time.time()
    new: List[Sample] = []
    assigner = _assigner(args)
    rounds = max(1, args.rounds)
    print(f"Calibration: {rounds} round(s) x {len(gestures)} gestures x {args.samples} samples "
          f"= {rounds * len(gestures) * args.samples} frames. Each round asks for a different hand position.")
    with _tracker(args) as tracker, _source(args) as src:
        for r in range(rounds):
            hint = ROUND_HINTS[r % len(ROUND_HINTS)]
            print(f"\n##### Round {r + 1}/{rounds}: {hint} #####")
            # One "session" per round, so `evaluate --method session` can test each
            # round against a model trained on the others.
            session = f"{stamp}-r{r + 1}"
            for g in gestures:
                sides = ["left", "right"] if g == NEUTRAL_LABEL and args.max_hands > 1 else gesture_sides
                got = _record_gesture(tracker, src, assigner, g, sides, args.samples, args.interval, session,
                                      not args.no_preview, hint=hint, progress=f"Round {r + 1}/{rounds}: ")
                if got is None:
                    print("Calibration aborted; nothing saved.")
                    return 1
                for smp in got:
                    smp.meta["round"] = r + 1
                new += got
    if not new:
        print("No samples recorded.")
        return 1
    if args.replace and profile.samples_path.exists():
        profile.samples_path.unlink()
    append_samples(profile.samples_path, new)

    # Each hand's resting position becomes its centre for palm-offset (look) control.
    rest = [s for s in new if s.label == NEUTRAL_LABEL] or new

    def mean_palm(items):
        palms = [HandObservation(s.array, s.handedness, 1.0).palm_center for s in items]
        return [round(float(v), 4) for v in np.mean(palms, axis=0)] if palms else None

    for side in ("left", "right"):
        pos = mean_palm([s for s in rest if s.meta.get("side") == side])
        if pos:
            settings[f"neutral_palm_{side}"] = pos
    settings["neutral_palm"] = mean_palm([s for s in rest if s.meta.get("side") in gesture_sides]) or mean_palm(rest)
    profile.save_settings(settings)
    clf = _train(profile, settings, args.k, args.reject, args.max_per_class)
    print(f"\nSaved {len(new)} samples to {profile.samples_path}")
    print(f"Model trained on {len(clf.labels)} gestures: {', '.join(clf.labels)} -> {profile.model_path}")
    print(f"Hand roles: left = {roles['left']}, right = {roles['right']}")
    print(f"Calibration took {time.time() - started:.0f}s (target < 180s)")
    _report_calibration_accuracy(new, args)
    return 0


def _report_calibration_accuracy(new: List[Sample], args) -> None:
    """Leave-one-round-out accuracy: honest, because rounds use different hand positions."""
    from .evaluate import cross_session, cross_validate

    try:
        if len({s.session for s in new}) >= 2:
            rep = cross_session(new, k=args.k, reject_factor=args.reject)
            print(f"Accuracy on each round, trained on the other rounds: {rep['accuracy']:.1%}")
            for name, acc in rep["per_class"].items():
                print(f"   {name:<12} recall {acc['recall']:.0%}")
            weak = [n for n, m in rep["per_class"].items() if m["recall"] < 0.9]
            if weak:
                print(f"Tip: {', '.join(weak)} below 90%. Make those gestures more distinct, or run "
                      "calibrate again (without --replace) to add more samples.")
        else:
            rep = cross_validate(new, k=args.k, reject_factor=args.reject)
            print(f"Cross-validated accuracy on recordings: {rep['accuracy']:.1%}")
    except ValueError as e:
        print(f"(skipped accuracy check: {e})")


def cmd_train(args) -> int:
    profile = _profile(args)
    settings = profile.load_settings()
    clf = _train(profile, settings, args.k, args.reject, args.max_per_class)
    print(f"Trained on {len(clf.labels)} gestures: {', '.join(clf.labels)} -> {profile.model_path}")
    _report_calibration_accuracy(load_samples(profile.samples_path), args)
    return 0


def cmd_run(args) -> int:
    from .camera import show
    from .pipeline import event_messages, frame_message
    from .server import GestureServer

    profile = _profile(args)
    settings = profile.load_settings()
    clf = _load_model(profile, settings)
    pipe = _pipeline(args, clf, settings)
    hello = {
        "profile": profile.name,
        "gestures": clf.labels,
        "non_action": [NONE_LABEL, NEUTRAL_LABEL],
        "swipe": not args.no_swipe,
        "roles": pipe.roles,
        "max_hands": args.max_hands,
    }
    seq = 0
    guide = _rest_guide(args, profile, pipe, settings)
    note, note_until = "", 0.0
    with _tracker(args) as tracker, _source(args) as src, GestureServer(args.host, args.port, hello) as server:
        print(f"Streaming gestures on tcp://{args.host}:{server.port} (protocol v{PROTOCOL_VERSION}). Ctrl+C to stop.")
        if guide is not None:
            print("Preview: the faint outlines show where each hand rests (zero offset). "
                  "Press C in the preview to make where your hands are now the new resting spot.")
        try:
            for frame, t in src:
                t0 = time.perf_counter()
                res = pipe.step(tracker.process(frame, t * 1000), t)
                latency = (time.perf_counter() - t0) * 1000
                for ev in event_messages(res, seq):
                    server.send(ev)
                    if args.verbose:
                        print(json.dumps(ev))
                server.send(frame_message(res, seq, latency))
                seq += 1
                if not args.no_preview:
                    lines = [f"{latency:.0f} ms   clients: {server.client_count}   C = re-centre"]
                    if time.time() < note_until:
                        lines.append(note)
                    _overlay(frame, res, lines, guide)
                    key = show(WINDOW, frame)
                    if key in (27, ord("q")):
                        break
                    if key in (ord("c"), ord("C")):
                        done = _recentre(pipe, res, profile, settings)
                        note = (f"New resting spot saved: {', '.join(done)} hand" if done
                                else "No hand in view to re-centre")
                        note_until = time.time() + 2.0
                        print(note)
        except KeyboardInterrupt:
            pass
    return 0


def cmd_test(args) -> int:
    """Guided accuracy test: prompts each gesture several times in random order."""
    from .camera import put_text, show
    from .evaluate import latency_summary, score, write_report

    profile = _profile(args)
    settings = profile.load_settings()
    clf = _load_model(profile, settings)
    gestures = [g for g in (args.gestures.split(",") if args.gestures else clf.labels) if g != NEUTRAL_LABEL]
    order = gestures * args.repeats
    random.Random(args.seed).shuffle(order)
    pipe = _pipeline(args, clf, settings)
    session = "test-" + time.strftime("%Y%m%d-%H%M%S")
    trials, latencies, frame_true, frame_pred = [], [], [], []
    recorded: List[Sample] = []

    with _tracker(args) as tracker, _source(args) as src:
        print(f"Accuracy test: {len(order)} trials. Follow the prompt on screen.")
        for i, target in enumerate(order):
            phases = [("relax", args.relax), ("settle", args.settle), ("score", args.window)]
            window_labels: List[str] = []
            first_hit = None
            prompt_t = None
            for phase, dur in phases:
                end = time.time() + dur
                if phase == "settle":
                    prompt_t = time.time()
                for frame, t in src:
                    t0 = time.perf_counter()
                    hands = tracker.process(frame, t * 1000)
                    res = pipe.step(hands, t)
                    latencies.append((time.perf_counter() - t0) * 1000)
                    if phase != "relax" and first_hit is None and res.gesture == target:
                        first_hit = (time.time() - prompt_t) * 1000
                    if phase == "score":
                        window_labels.append(res.gesture)
                        frame_true.append(target)
                        frame_pred.append(res.prediction.label if res.prediction else NONE_LABEL)
                        if res.hand is not None:
                            sample = _sample(res.hand, target, session, t)
                            sample.meta.update(side=res.primary, mediapipe_label=res.hand.handedness)
                            sample.handedness = res.primary.capitalize()
                            recorded.append(sample)
                    if not args.no_preview:
                        text = "Relax your hand" if phase == "relax" else f"Show: {target.upper()}"
                        _overlay(frame, res, [f"Trial {i + 1}/{len(order)}", text])
                        if show(WINDOW, frame) in (27, ord("q")):
                            print("Test aborted.")
                            return 1
                    if time.time() >= end:
                        break
            predicted = Counter(window_labels).most_common(1)[0][0] if window_labels else NONE_LABEL
            trials.append({"target": target, "predicted": predicted, "reaction_ms": first_hit})
            print(f"  {i + 1:>2}. {target:<10} -> {predicted:<10} {'ok' if predicted == target else 'MISS'}")

    report = score([t["target"] for t in trials], [t["predicted"] for t in trials])
    report["method"] = "guided live test (majority stable gesture per trial)"
    report["frame_level"] = {k: v for k, v in score(frame_true, frame_pred).items() if k in ("n", "accuracy", "rejected")}
    report["latency"] = latency_summary(latencies)
    hits = [t["reaction_ms"] for t in trials if t["reaction_ms"] is not None]
    report["recognition_time_ms"] = latency_summary(hits)
    report["trials"] = trials
    data_path = profile.reports_dir / f"{session}.jsonl"
    append_samples(data_path, recorded)
    report["recorded_samples"] = str(data_path)
    path = write_report(report, profile.reports_dir, "live-test", "Live gesture accuracy test")
    print(f"\nTrial accuracy: {report['accuracy']:.1%}  (frame-level {report['frame_level']['accuracy']:.1%})")
    print(f"Processing latency p95: {report['latency'].get('p95_ms')} ms")
    print(f"Report: {path}\nLabelled frames for holdout evaluation: {data_path}")
    return 0


def cmd_idle_test(args) -> int:
    """Run while the user is NOT gesturing (talking, resting, using keyboard)."""
    from .camera import put_text, show
    from .evaluate import false_activation_rate, write_report

    profile = _profile(args)
    settings = profile.load_settings()
    clf = _load_model(profile, settings)
    pipe = _pipeline(args, clf, settings)
    duration = args.minutes * 60
    fired: List[dict] = []
    start = time.time()
    with _tracker(args) as tracker, _source(args) as src:
        print(f"Idle test for {args.minutes:g} min. Do NOT make gestures; behave normally.")
        try:
            for frame, t in src:
                res = pipe.step(tracker.process(frame, t * 1000), t)
                for ev in res.events:
                    if ev["event"] in ("start", "swipe"):
                        fired.append({"t": round(time.time() - start, 1), **ev})
                        print(f"  false activation at {fired[-1]['t']}s: {ev}")
                if not args.no_preview:
                    left = duration - (time.time() - start)
                    _overlay(frame, res, [f"IDLE TEST {left:.0f}s left", f"false activations: {len(fired)}"])
                    if show(WINDOW, frame) in (27, ord("q")):
                        break
                if time.time() - start >= duration:
                    break
        except KeyboardInterrupt:
            pass
    report = {"method": "idle test", "idle": false_activation_rate(len(fired), time.time() - start), "fired": fired}
    path = write_report(report, profile.reports_dir, "idle-test", "Idle false-activation test")
    print(json.dumps(report["idle"], indent=2))
    print(f"Report: {path}")
    return 0


def cmd_testmode(args) -> int:
    """Testing mode: accuracy, gesture -> game latency and false activations in one run.

    Streams gestures to the game like ``run`` (so the mod acts on them) and
    reads the mod's status stream to time each key press. See testmode.py.
    """
    from .camera import show
    from .pipeline import event_messages, frame_message
    from .server import GestureServer
    from .testmode import ModStatusListener, TestMode, make_plan, summarize, to_markdown, write_outputs

    profile = _profile(args)
    settings = profile.load_settings()
    clf = _load_model(profile, settings)
    gestures = [g.strip() for g in (args.gestures.split(",") if args.gestures else clf.labels) if g.strip()]
    unknown = [g for g in gestures if g not in clf.labels and g not in ("swipe_left", "swipe_right")]
    if unknown:
        raise SystemExit(f"Not in this profile's model: {', '.join(unknown)} (trained: {', '.join(clf.labels)})")
    if args.swipes and not args.no_swipe:
        gestures += [s for s in ("swipe_left", "swipe_right") if s not in gestures]
    plan = make_plan(gestures, args.repeats, args.seed)
    pipe = _pipeline(args, clf, settings)
    tm = TestMode(plan, args.relax, args.settle, args.window, args.idle_seconds, lead_in=args.lead_in)
    hello = {"profile": profile.name, "gestures": clf.labels, "non_action": [NONE_LABEL, NEUTRAL_LABEL],
             "swipe": not args.no_swipe, "roles": pipe.roles, "max_hands": args.max_hands}
    preview = not args.no_preview
    guide = _rest_guide(args, profile, pipe, settings)
    processing: List[float] = []
    seq = 0
    last_phase = None

    listener = ModStatusListener(args.host, args.status_port) if not args.no_game else None
    with _tracker(args) as tracker, _source(args) as src, GestureServer(args.host, args.port, hello) as server:
        if listener:
            listener.start()
        print(f"Testing mode: {len(plan)} trials ({', '.join(sorted(set(plan)))}) x{args.repeats}"
              + (f", then {args.idle_seconds:.0f} s idle." if args.idle_seconds > 0 else "."))
        print(f"Streaming gestures on tcp://{args.host}:{server.port}; reading the mod on port {args.status_port}.")
        started = None
        last_t = time.time()
        wait_until = time.time() + args.wait_game
        try:
            for frame, t in src:
                last_t = t
                t0 = time.perf_counter()
                res = pipe.step(tracker.process(frame, t * 1000), t)
                proc_ms = (time.perf_counter() - t0) * 1000
                for ev in event_messages(res, seq):
                    server.send(ev)
                sent_t = time.time()
                server.send(frame_message(res, seq, proc_ms))
                seq += 1
                game_line = listener.describe() if listener else "Game: not used (--no-game)"

                if started is None:
                    # Waiting room: let the mod connect and the player get in position.
                    ready = listener is None or listener.game_ready
                    lines = [game_line,
                             "Stand looking at a block in a test world.",
                             ("SPACE = start" if preview else "Starting...") + ("" if ready else "  (waiting for the game)")]
                    go = (not preview) and (ready or time.time() >= wait_until)
                    if preview:
                        _overlay(frame, res, lines, guide)
                        key = show(WINDOW, frame)
                        if key in (27, ord("q")):
                            break
                        go = key == ord(" ")
                    if go:
                        started = time.time()
                        print(game_line)
                        if listener and not listener.game_ready:
                            print("Warning: the game is not connected, so latency is measured up to the vision "
                                  "process only and false activations come from vision events.")
                    continue

                processing.append(proc_ms)
                tm.step(res, sent_t)
                lines = tm.prompt(res.t)
                if tm.phase != last_phase:  # terminal prompts, for --no-preview
                    if tm.phase == "lead_in":
                        print(f"  Starting in {args.lead_in:.0f} s. Click into Minecraft.")
                    elif tm.phase == "settle":
                        print(f"  {lines[0]}: {lines[1]}")
                    elif tm.phase == "idle_intro":
                        print(f"  Idle part next ({args.idle_seconds:.0f} s): play normally, NO gestures.")
                    elif tm.phase == "idle":
                        print("  Idle part started.")
                    last_phase = tm.phase
                if preview:
                    _overlay(frame, res, lines + [game_line], guide)
                    if show(WINDOW, frame) in (27, ord("q")):
                        break
                if tm.done:
                    break
        except KeyboardInterrupt:
            pass
        if started is not None and not tm.done:  # quit, Ctrl+C, or the video file ended
            tm.abort(last_t)
            print("Stopped early; reporting the finished trials.")
        if started is not None:
            time.sleep(0.5)  # let the last key presses arrive from the mod
        actions = listener.snapshot() if listener else []
        connected = bool(listener and (listener.game_ready or actions))
        if listener:
            listener.close()
    if started is None:
        print("Test cancelled before it started.")
        return 1

    for tr in tm.trials:
        print(f"  {tr.index:>2}. {tr.target:<12} -> {tr.predicted:<12} {'ok' if tr.correct else 'MISS'}")
    report = summarize(tm, actions, connected, processing, settings={
        "profile": profile.name, "repeats": args.repeats, "relax": args.relax, "settle": args.settle,
        "window": args.window, "idle_seconds": args.idle_seconds, "min_frames": args.min_frames,
        "min_confidence": args.min_confidence, "k": args.k, "reject": args.reject,
    })
    out = Path(args.out) if args.out else profile.reports_dir
    paths = write_outputs(report, out)
    print()
    print(to_markdown(report).split("\n## ")[0].strip())
    print(f"\nReport: {paths['markdown']}\nTrials CSV: {paths['trials_csv']}\nIdle CSV: {paths['idle_csv']}")
    return 0


def cmd_evaluate(args) -> int:
    from .evaluate import cross_session, cross_validate, holdout, to_markdown, write_report

    profile = _profile(args)
    settings = profile.load_settings()
    data = [Path(p) for p in args.data] if args.data else [profile.samples_path]
    samples = load_samples(data)
    opts = dict(k=args.k, reject_factor=args.reject, mirror_left=settings["mirror_left"], rotate=settings["rotate"])
    if args.method == "cv":
        report = cross_validate(samples, folds=args.folds, **opts)
    elif args.method == "session":
        report = cross_session(samples, **opts)
    else:
        if not args.test:
            raise SystemExit("--test FILE is required for --method holdout")
        report = holdout(samples, load_samples([Path(p) for p in args.test]), **opts)
    print(to_markdown(report, "Offline accuracy"))
    out = Path(args.out) if args.out else profile.reports_dir
    print(f"Report: {write_report(report, out, 'offline-' + args.method, 'Offline gesture accuracy')}")
    return 0


def cmd_benchmark(args) -> int:
    from .evaluate import latency_summary
    from .features import extract_features

    profile = _profile(args)
    settings = profile.load_settings()
    clf = None
    if profile.model_path.exists() or profile.samples_path.exists():
        clf = _load_model(profile, settings)
    track_ms, clf_ms = [], []
    detected = 0
    cpu0, wall0 = time.process_time(), time.time()
    with _tracker(args) as tracker, _source(args) as src:
        for i, (frame, t) in enumerate(src):
            if i >= args.frames:
                break
            t0 = time.perf_counter()
            hands = tracker.process(frame, t * 1000)
            track_ms.append((time.perf_counter() - t0) * 1000)
            if hands:
                detected += 1
                if clf is not None:
                    t1 = time.perf_counter()
                    clf.predict(extract_features(hands[0].landmarks, hands[0].handedness))
                    clf_ms.append((time.perf_counter() - t1) * 1000)
    wall = time.time() - wall0
    result = {
        "frames": len(track_ms),
        "hand_detected": round(detected / max(1, len(track_ms)), 3),
        "tracking": latency_summary(track_ms),
        "classifier": latency_summary(clf_ms) if clf else "no profile model; skipped",
        "fps": round(len(track_ms) / wall, 1) if wall else None,
        "cpu_percent_of_one_core": round(100 * (time.process_time() - cpu0) / wall, 1) if wall else None,
        "gpu": "not used (MediaPipe runs on the CPU/XNNPACK delegate)",
    }
    print(json.dumps(result, indent=2))
    return 0


def cmd_simulate(args) -> int:
    from .simulate import run

    return run(args)


def cmd_listen(args) -> int:
    with socket.create_connection((args.host, args.port)) as s, s.makefile("r", encoding="utf-8") as fh:
        print(f"Connected to {args.host}:{args.port}")
        try:
            for line in fh:
                msg = json.loads(line)
                if args.events and msg.get("type") == "frame":
                    continue
                print(json.dumps(msg))
        except KeyboardInterrupt:
            pass
    return 0


# ------------------------------------------------------------------------ main
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gesturecraft-vision", description="GestureCraft vision & ML module")
    sub = p.add_subparsers(dest="command", required=True)

    def common(sp, camera=True, pipeline=False, model=True):
        sp.add_argument("--profile", default="default", help="user profile name (default: %(default)s)")
        sp.add_argument("--home", help="profiles folder (default: ~/.gesturecraft or $GESTURECRAFT_HOME)")
        if model:
            sp.add_argument("--k", type=int, default=5, help="k-NN neighbours")
            sp.add_argument("--reject", type=float, default=2.0,
                            help="reject poses farther than this x typical spread (0 = never reject)")
        if camera:
            sp.add_argument("--camera", default="0", help="camera index or video file")
            sp.add_argument("--no-mirror", action="store_true", help="do not flip the image horizontally")
            sp.add_argument("--no-preview", action="store_true", help="no OpenCV window")
            sp.add_argument("--preview-scale", type=float, metavar="SCALE",
                            help="preview window size as a fraction of 640x480, e.g. 0.5 (0.25-2). "
                                 "Also + / - in the preview, or drag its edge. Remembered for next time")
            sp.add_argument("--preview-corner", choices=[*CORNERS, "none"],
                            help="put the preview in this corner of the screen ('none' = let Windows "
                                 "place it). Remembered for next time")
            sp.add_argument("--model", help="path to hand_landmarker.task (downloaded if omitted)")
            sp.add_argument("--min-detection", type=float, default=0.5)
            sp.add_argument("--max-hands", type=int, default=2, choices=[1, 2],
                            help="hands to track (1 = single-hand mode, any hand does gestures)")
            sp.add_argument("--camera-hand", choices=["left", "right", "none"],
                            help="hand used for looking around; the other does gestures. "
                                 "'none' = both hands do gestures (default: saved setting, else left)")
            sp.add_argument("--swap-hands", action="store_true",
                            help="swap left/right if `check` shows them on the wrong hands")
            sp.add_argument("--camera-timeout", type=float, default=10.0,
                            help="seconds to wait for each camera backend to deliver a frame")
        if pipeline:
            from .rest import DEFAULT_DEAD_ZONE, DEFAULT_FULL_SPEED_AT

            sp.add_argument("--no-outline", action="store_true",
                            help="do not draw the resting-position hand outlines in the preview")
            sp.add_argument("--look-dead-zone", type=float, default=DEFAULT_DEAD_ZONE,
                            help="dead zone drawn around the camera hand's resting spot (drawing only; "
                                 "the game uses look.dead_zone in its settings.json)")
            sp.add_argument("--look-full-speed", type=float, default=DEFAULT_FULL_SPEED_AT,
                            help="full-speed ring drawn around it (drawing only, like --look-dead-zone)")
        if pipeline:
            sp.add_argument("--min-frames", type=int, default=4, help="frames a gesture must hold to switch")
            sp.add_argument("--min-confidence", type=float, default=0.6)
            sp.add_argument("--no-swipe", action="store_true", help="disable thumb-swipe detection")

    sp = sub.add_parser("check", help="camera and lighting check")
    common(sp, model=False)
    sp.add_argument("--seconds", type=float, default=5)
    sp.set_defaults(func=cmd_check)

    sp = sub.add_parser("calibrate", help="record gestures and train")
    common(sp)
    sp.add_argument("--gestures", default=",".join(DEFAULT_GESTURES))
    sp.add_argument("--samples", type=int, default=30, help="samples per gesture per round")
    sp.add_argument("--rounds", type=int, default=3,
                    help="rounds, each at a different hand position/distance (default 3 -> 90 samples per gesture)")
    sp.add_argument("--interval", type=float, default=0.1, help="seconds between samples")
    sp.add_argument("--max-per-class", type=int, default=400,
                    help="cap on stored samples per gesture used for training (keeps k-NN fast)")
    sp.add_argument("--replace", action="store_true", help="discard earlier recordings for this profile")
    sp.set_defaults(func=cmd_calibrate)

    sp = sub.add_parser("train", help="retrain from recorded samples")
    common(sp, camera=False)
    sp.add_argument("--max-per-class", type=int, default=400)
    sp.set_defaults(func=cmd_train)

    sp = sub.add_parser("run", help="live recognition + socket stream")
    common(sp, pipeline=True)
    sp.add_argument("--host", default=DEFAULT_HOST)
    sp.add_argument("--port", type=int, default=DEFAULT_PORT)
    sp.add_argument("--verbose", action="store_true", help="print events")
    sp.set_defaults(func=cmd_run)

    sp = sub.add_parser("test", help="guided live accuracy test")
    common(sp, pipeline=True)
    sp.add_argument("--gestures", help="comma list (default: all trained except neutral)")
    sp.add_argument("--repeats", type=int, default=5, help="trials per gesture")
    sp.add_argument("--relax", type=float, default=1.0)
    sp.add_argument("--settle", type=float, default=1.5, help="seconds to form the gesture before scoring")
    sp.add_argument("--window", type=float, default=1.0, help="seconds scored per trial")
    sp.add_argument("--seed", type=int)
    sp.set_defaults(func=cmd_test)

    sp = sub.add_parser("idle-test", help="false activations while not gesturing")
    common(sp, pipeline=True)
    sp.add_argument("--minutes", type=float, default=5)
    sp.set_defaults(func=cmd_idle_test)

    sp = sub.add_parser("testmode", help="testing mode: accuracy, gesture->game latency, false activations")
    common(sp, pipeline=True)
    sp.add_argument("--gestures", help="comma list (default: all trained except neutral)")
    sp.add_argument("--swipes", action="store_true", help="also test swipe_left and swipe_right")
    sp.add_argument("--repeats", type=int, default=5, help="trials per gesture (default: %(default)s)")
    sp.add_argument("--relax", type=float, default=1.0, help="seconds of rest before each prompt")
    sp.add_argument("--settle", type=float, default=1.5, help="seconds to form the gesture before scoring")
    sp.add_argument("--window", type=float, default=1.0, help="seconds scored per trial")
    sp.add_argument("--idle-seconds", type=float, default=60.0,
                    help="idle part for false activations per minute (0 = skip; default: %(default)s)")
    sp.add_argument("--lead-in", type=float, default=3.0,
                    help="seconds after starting before trial 1, to click back into Minecraft")
    sp.add_argument("--seed", type=int)
    sp.add_argument("--host", default=DEFAULT_HOST)
    sp.add_argument("--port", type=int, default=DEFAULT_PORT, help="gesture stream port the mod connects to")
    sp.add_argument("--status-port", type=int, default=4766, help="the mod's status stream port")
    sp.add_argument("--no-game", action="store_true", help="do not read the mod (vision-only latency)")
    sp.add_argument("--wait-game", type=float, default=15.0,
                    help="with --no-preview: seconds to wait for the game before starting anyway")
    sp.add_argument("--out", help="report folder (default: profile reports/)")
    sp.set_defaults(func=cmd_testmode)

    sp = sub.add_parser("evaluate", help="offline accuracy from recordings")
    common(sp, camera=False)
    sp.add_argument("--data", nargs="+", help="sample .jsonl files/folders (default: profile samples)")
    sp.add_argument("--method", choices=["cv", "session", "holdout"], default="cv")
    sp.add_argument("--folds", type=int, default=5)
    sp.add_argument("--test", nargs="+", help="held-out .jsonl for --method holdout")
    sp.add_argument("--out", help="report folder (default: profile reports/)")
    sp.set_defaults(func=cmd_evaluate)

    sp = sub.add_parser("benchmark", help="per-frame latency")
    common(sp, model=False)
    sp.add_argument("--frames", type=int, default=300)
    sp.set_defaults(func=cmd_benchmark)

    sp = sub.add_parser("listen", help="print the socket stream")
    sp.add_argument("--host", default=DEFAULT_HOST)
    sp.add_argument("--port", type=int, default=DEFAULT_PORT)
    sp.add_argument("--events", action="store_true", help="only events, not per-frame messages")
    sp.set_defaults(func=cmd_listen)

    sp = sub.add_parser("simulate", help="fake gesture stream from typed commands (no webcam)")
    sp.add_argument("--host", default=DEFAULT_HOST)
    sp.add_argument("--port", type=int, default=DEFAULT_PORT)
    sp.add_argument("--camera-hand", choices=["left", "right", "none"], default="left")
    sp.add_argument("--gestures", default=",".join(DEFAULT_GESTURES), help="labels announced in hello")
    sp.add_argument("--script", help="run commands from this file instead of the keyboard")
    sp.add_argument("--wait-client", action="store_true", help="wait for a client before running the script")
    sp.add_argument("--echo", action="store_true", help="print script lines as they run")
    sp.set_defaults(func=cmd_simulate)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args) or 0
    except RuntimeError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
