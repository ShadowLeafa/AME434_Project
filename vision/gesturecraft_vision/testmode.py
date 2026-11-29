"""Testing mode: measures the evaluation table's metrics in one guided run.

| Metric                      | Target                 | How it is measured here                         |
|-----------------------------|------------------------|-------------------------------------------------|
| Gesture accuracy (%)        | 70 or higher           | prompted trials, debounced gesture vs. prompt   |
| Input latency (ms)          | 300 or less            | gesture onset on camera -> key pressed in game  |
| False activations (per min) | 5 or less              | idle period at the end, activations per minute  |
| User study task success     | 4/6 actions completed  | not measured here (that is the user study)      |

The run has two parts:

1. **Trials.** Each gesture is prompted ``repeats`` times in random order.
   A trial is relax -> prompt (settle) -> scoring window. The predicted
   gesture is the most common debounced gesture in the scoring window.
2. **Idle.** The user keeps playing without making gestures; every gesture
   that still fires counts as a false activation.

Latency. The *onset* of a trial is the capture time of the first camera frame
after the prompt in which the classifier already sees the prompted gesture.
From there:

* ``vision_latency_ms``: onset -> the ``start`` event leaving the vision
  process (debouncing + tracking + classification).
* ``game_latency_ms``: onset -> the mod pressing the key, from the mod's
  ``action`` message on its status stream (mod/docs/STATUS.md). This is the
  number for the table. Both processes run on one computer, so their clocks
  agree.
* ``mod_latency_ms``: what the mod itself reports (capture of the frame that
  fired the event -> key press). It excludes debouncing.

Not included: the time the hand takes to move, and the camera's own exposure
and buffering before OpenCV hands the frame over (typically 30 to 60 ms).

Everything here is driven by ``FrameResult`` objects and timestamps, so it
runs the same on a live camera, a video file or synthetic frames in tests.
"""

from __future__ import annotations

import csv
import json
import random
import socket
import threading
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

from .classifier import NEUTRAL_LABEL, NONE_LABEL
from .evaluate import (
    ACCURACY_TARGET,
    FALSE_ACTIVATIONS_PER_MIN_TARGET,
    LATENCY_TARGET_MS,
    latency_summary,
    score,
)
from .pipeline import FrameResult

DEFAULT_STATUS_PORT = 4766

# Mod action phases that mean "a key was pressed now" and carry latency_ms.
INPUT_PHASES = ("tap", "start", "toggle_on", "toggle_off")
# Phases that count as the game doing something the user did not ask for.
ACTIVATION_PHASES = INPUT_PHASES + ("confirm_pending", "lock", "unlock")

SWIPES = ("swipe_left", "swipe_right")


# ----------------------------------------------------------------- mod status
class ModStatusListener:
    """Reads the mod's status stream (TCP 4766) on a background thread.

    Keeps every ``action`` message plus the latest ``status``. Reconnects
    until closed, so it does not matter whether the game starts first.
    """

    def __init__(self, host: str = "127.0.0.1", port: int = DEFAULT_STATUS_PORT, retry_s: float = 1.0):
        self.host, self.port, self.retry_s = host, port, retry_s
        self.actions: List[Dict] = []
        self.status: Optional[Dict] = None
        self.connected = False
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._sock: Optional[socket.socket] = None
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self) -> "ModStatusListener":
        self._thread.start()
        return self

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                sock = socket.create_connection((self.host, self.port), timeout=self.retry_s)
            except OSError:
                self._stop.wait(self.retry_s)
                continue
            sock.settimeout(None)
            self._sock = sock
            self.connected = True
            try:
                with sock.makefile("r", encoding="utf-8") as fh:
                    for line in fh:
                        self._handle(line)
            except (OSError, ValueError):
                pass
            finally:
                self.connected = False
                self._sock = None
                sock.close()

    def _handle(self, line: str) -> None:
        try:
            msg = json.loads(line)
        except ValueError:
            return
        kind = msg.get("type")
        with self._lock:
            if kind == "action":
                msg["recv_t"] = time.time()
                self.actions.append(msg)
            elif kind == "status":
                self.status = msg

    @property
    def game_ready(self) -> bool:
        """The mod is up and connected to this vision process."""
        st = self.status
        return self.connected and bool(st and st.get("vision"))

    def snapshot(self) -> List[Dict]:
        with self._lock:
            return list(self.actions)

    def describe(self) -> str:
        if not self.connected:
            return "Game: not connected (latency will be vision only)"
        st = self.status or {}
        if not st.get("vision"):
            return "Game: mod running, not yet connected to vision"
        if not st.get("enabled", True):
            return "Game: PAUSED (F8 to resume)"
        mapping = st.get("mapping") or {}
        shown = ", ".join(f"{g}>{a}" for g, a in mapping.items() if not g.startswith("swipe"))
        return f"Game: {st.get('context')}  {shown}"

    def close(self) -> None:
        self._stop.set()
        sock = self._sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self._thread.join(timeout=2)

    def __enter__(self) -> "ModStatusListener":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.close()


# --------------------------------------------------------------------- trials
@dataclass
class Trial:
    index: int
    target: str
    prompt_t: float = 0.0
    score_t: float = 0.0
    end_t: float = 0.0
    hand: Optional[str] = None
    predicted: str = NONE_LABEL
    correct: bool = False
    onset_t: Optional[float] = None  # first frame the classifier saw the target after the prompt
    detected_t: Optional[float] = None  # frame that produced the start/swipe event
    sent_t: Optional[float] = None  # wall clock when that event left the vision process
    game_action: Optional[str] = None
    game_context: Optional[str] = None
    game_phase: Optional[str] = None
    game_t: Optional[float] = None
    mod_latency_ms: Optional[float] = None  # the mod's own latency_ms for that key press
    note: str = ""
    labels: List[str] = field(default_factory=list, repr=False)
    swipes: List[str] = field(default_factory=list, repr=False)

    @property
    def is_swipe(self) -> bool:
        return self.target in SWIPES

    @staticmethod
    def _ms(a: Optional[float], b: Optional[float]) -> Optional[float]:
        return round((b - a) * 1000.0, 1) if a is not None and b is not None else None

    @property
    def reaction_ms(self) -> Optional[float]:
        """Prompt -> onset. Mostly human reaction time; not part of input latency."""
        return self._ms(self.prompt_t, self.onset_t)

    @property
    def vision_latency_ms(self) -> Optional[float]:
        return self._ms(self.onset_t, self.sent_t)

    @property
    def game_latency_ms(self) -> Optional[float]:
        return self._ms(self.onset_t, self.game_t)


def make_plan(gestures: Sequence[str], repeats: int, seed: Optional[int] = None) -> List[str]:
    order = [g for g in gestures if g not in (NEUTRAL_LABEL, NONE_LABEL)] * max(1, repeats)
    random.Random(seed).shuffle(order)
    return order


class TestMode:
    """Phase state machine for one test run. Feed it every frame with ``step``.

    Phases: ``lead_in`` (once, if set), then ``relax`` -> ``settle`` -> ``score`` for each trial, then
    ``idle_intro`` -> ``idle`` -> ``done``. Time comes from the frames, so
    the same code works live, on video files and in tests.
    """

    __test__ = False  # not a pytest test class

    def __init__(self, plan: Sequence[str], relax: float = 1.0, settle: float = 1.5, window: float = 1.0,
                 idle_seconds: float = 60.0, idle_intro: float = 3.0, lead_in: float = 0.0):
        self.trials = [Trial(i + 1, target) for i, target in enumerate(plan)]
        self.relax, self.settle, self.window = relax, settle, window
        self.idle_seconds, self.idle_intro, self.lead_in = idle_seconds, idle_intro, lead_in
        if not self.trials:
            self.phase = "idle_intro" if idle_seconds > 0 else "done"
        else:
            self.phase = "lead_in" if lead_in > 0 else "relax"
        self.index = 0
        self._phase_start: Optional[float] = None
        self.idle_start_t: Optional[float] = None
        self.idle_end_t: Optional[float] = None
        self.idle_events: List[Dict] = []

    # ------------------------------------------------------------- state
    @property
    def done(self) -> bool:
        return self.phase == "done"

    @property
    def trial(self) -> Optional[Trial]:
        return self.trials[self.index] if self.index < len(self.trials) else None

    def _enter(self, phase: str, t: float) -> None:
        self.phase, self._phase_start = phase, t
        tr = self.trial
        if phase == "settle" and tr:
            tr.prompt_t = t
        elif phase == "score" and tr:
            tr.score_t = t
        elif phase == "idle":
            self.idle_start_t = t
        elif phase == "done" and self.idle_start_t is not None:
            self.idle_end_t = t

    def _duration(self) -> float:
        return {"lead_in": self.lead_in, "relax": self.relax, "settle": self.settle, "score": self.window,
                "idle_intro": self.idle_intro, "idle": self.idle_seconds}.get(self.phase, 0.0)

    # -------------------------------------------------------------- step
    def step(self, res: FrameResult, sent_t: Optional[float] = None) -> None:
        """Process one frame. ``sent_t`` = wall time its events were sent to the game."""
        t = res.t
        sent_t = t if sent_t is None else sent_t
        if self._phase_start is None:
            self._phase_start = t
        if self.phase in ("settle", "score"):
            self._observe_trial(res, sent_t)
        elif self.phase == "idle":
            for ev in res.events:
                if ev["event"] in ("start", "swipe"):
                    self.idle_events.append({"t": t, "sent_t": sent_t, **ev})
        # advance (possibly through several short phases on a slow frame)
        while not self.done and t - self._phase_start >= self._duration():
            self._advance(self._phase_start + self._duration())

    def _advance(self, t: float) -> None:
        if self.phase == "lead_in":
            self._enter("relax", t)
        elif self.phase == "relax":
            self._enter("settle", t)
        elif self.phase == "settle":
            self._enter("score", t)
        elif self.phase == "score":
            self._finish_trial(t)
            self.index += 1
            if self.trial is not None:
                self._enter("relax", t)
            else:
                self._enter("idle_intro" if self.idle_seconds > 0 else "done", t)
        elif self.phase == "idle_intro":
            self._enter("idle", t)
        elif self.phase == "idle":
            self._enter("done", t)

    def _observe_trial(self, res: FrameResult, sent_t: float) -> None:
        tr = self.trial
        hand = res.hands.get(res.primary) if res.hands else None
        if tr.hand is None and hand is not None and hand.hand is not None:
            tr.hand = res.primary
        if tr.is_swipe:
            direction = tr.target.split("_", 1)[1]
            for ev in res.events:
                if ev["event"] != "swipe" or ev.get("role", "gestures") != "gestures":
                    continue
                tr.swipes.append("swipe_" + ev["direction"])
                if ev["direction"] == direction and tr.detected_t is None:
                    tr.onset_t = tr.detected_t = res.t
                    tr.sent_t = sent_t
                    tr.hand = ev.get("hand", tr.hand)
            return
        raw = res.prediction.label if res.prediction else NONE_LABEL
        if tr.onset_t is None and raw == tr.target:
            tr.onset_t = res.t
        for ev in res.events:
            if (ev["event"] == "start" and ev["gesture"] == tr.target and tr.detected_t is None
                    and ev.get("role", "gestures") == "gestures"):
                tr.detected_t, tr.sent_t = res.t, sent_t
                tr.hand = ev.get("hand", tr.hand)
                if tr.onset_t is None:  # e.g. the gesture was held from before the prompt
                    tr.onset_t = res.t
        if self.phase == "score":
            tr.labels.append(res.gesture)

    def _finish_trial(self, t: float) -> None:
        tr = self.trial
        tr.end_t = t
        if tr.is_swipe:
            tr.predicted = (tr.target if tr.target in tr.swipes
                            else (tr.swipes[0] if tr.swipes else NONE_LABEL))
        else:
            tr.predicted = Counter(tr.labels).most_common(1)[0][0] if tr.labels else NONE_LABEL
        tr.correct = tr.predicted == tr.target

    def abort(self, t: float) -> None:
        """Stop early (user quit). Unfinished trials are dropped."""
        if self.phase == "idle":
            self.idle_end_t = t
        else:
            self.idle_start_t = self.idle_end_t = None
            self.idle_events = []
        self.trials = [tr for tr in self.trials if tr.end_t]
        self.phase = "done"

    # ------------------------------------------------------------ prompt
    def prompt(self, t: float) -> List[str]:
        """Lines for the preview window / terminal."""
        n = len(self.trials)
        left = max(0.0, self._duration() - (t - (self._phase_start or t)))
        if self.phase == "lead_in":
            return [f"Starting in {left:.0f} s", "Click into Minecraft now, then relax your hand"]
        if self.phase == "relax":
            return [f"Trial {self.index + 1}/{n}", "Relax your hand"]
        if self.phase in ("settle", "score"):
            what = self.trial.target.replace("_", " ").upper()
            return [f"Trial {self.index + 1}/{n}", f"SHOW: {what}" + ("  (hold it)" if self.phase == "score" else "")]
        if self.phase == "idle_intro":
            return ["Accuracy part done.", f"Idle part next ({self.idle_seconds:.0f} s): NO gestures. Starting in {left:.0f}"]
        if self.phase == "idle":
            return [f"IDLE {left:.0f}s left: play normally, NO gestures",
                    f"activations so far: {len(self.idle_events)}"]
        return ["Done"]


# -------------------------------------------------------------- game matching
def attach_game_actions(trials: Iterable[Trial], actions: Sequence[Dict], grace_s: float = 0.5) -> None:
    """Pair each trial with the first key press the mod made for that gesture.

    An action belongs to a trial when it names the trial's gesture (and hand,
    when known) and happened between the prompt and the end of the scoring
    window plus ``grace_s``.
    """
    for tr in trials:
        if not tr.end_t:
            continue
        lo, hi = tr.prompt_t, tr.end_t + grace_s
        mine = [a for a in actions
                if a.get("gesture") == tr.target and lo <= float(a.get("t", 0)) <= hi
                and (tr.hand is None or a.get("hand") in (None, tr.hand))]
        press = next((a for a in mine if a.get("phase") in INPUT_PHASES), None)
        if press is not None:
            tr.game_action, tr.game_context, tr.game_phase = press.get("action"), press.get("context"), press["phase"]
            tr.game_t = float(press["t"])
            lat = press.get("latency_ms")
            tr.mod_latency_ms = float(lat) if lat is not None else None
            if tr.onset_t is None:
                tr.note = "game acted but onset not seen"
        elif mine:
            a = mine[0]
            tr.game_action, tr.game_context, tr.game_phase = a.get("action"), a.get("context"), a.get("phase")
            tr.note = f"no key press ({a.get('phase')}{': ' + a['detail'] if a.get('detail') else ''})"
        elif tr.detected_t is not None:
            tr.note = "no game action (is the gesture mapped to something in this context?)"


def idle_activations(actions: Sequence[Dict], start_t: float, end_t: float) -> List[Dict]:
    return [a for a in actions if a.get("phase") in ACTIVATION_PHASES and start_t <= float(a.get("t", 0)) <= end_t]


# ------------------------------------------------------------------ reporting
TRIAL_COLUMNS = ["trial", "target", "hand", "predicted", "correct", "reaction_ms", "vision_latency_ms",
                 "game_latency_ms", "mod_latency_ms", "game_action", "game_context", "game_phase",
                 "prompt_t", "onset_t", "detected_t", "sent_t", "game_t", "note"]


def trial_row(tr: Trial) -> Dict:
    return {
        "trial": tr.index, "target": tr.target, "hand": tr.hand or "", "predicted": tr.predicted,
        "correct": int(tr.correct), "reaction_ms": tr.reaction_ms, "vision_latency_ms": tr.vision_latency_ms,
        "game_latency_ms": tr.game_latency_ms, "mod_latency_ms": tr.mod_latency_ms,
        "game_action": tr.game_action or "", "game_context": tr.game_context or "", "game_phase": tr.game_phase or "",
        "prompt_t": round(tr.prompt_t, 4), "onset_t": tr.onset_t, "detected_t": tr.detected_t,
        "sent_t": tr.sent_t, "game_t": tr.game_t, "note": tr.note,
    }


def summarize(tm: TestMode, game_actions: Optional[Sequence[Dict]] = None, game_connected: bool = False,
              processing_ms: Sequence[float] = (), settings: Optional[Dict] = None) -> Dict:
    """Build the report dict. ``game_actions`` = mod status-stream actions, if any."""
    trials = [tr for tr in tm.trials if tr.end_t]
    actions = list(game_actions or [])
    if actions:
        attach_game_actions(trials, actions)
    use_game = game_connected or bool(actions)

    acc = score([t.target for t in trials], [t.predicted for t in trials]) if trials else {"n": 0, "accuracy": 0.0}
    game_lat = [t.game_latency_ms for t in trials if t.game_latency_ms is not None]
    vision_lat = [t.vision_latency_ms for t in trials if t.vision_latency_ms is not None]
    latency = {
        "game": latency_summary(game_lat),
        "vision": latency_summary(vision_lat),
        "mod_reported": latency_summary([t.mod_latency_ms for t in trials if t.mod_latency_ms is not None]),
        "processing_per_frame": latency_summary(processing_ms),
        "reaction": latency_summary([t.reaction_ms for t in trials if t.reaction_ms is not None]),
    }
    if game_lat:
        head, source = latency["game"], "game"
    else:
        head, source = latency["vision"], "vision"
    latency["headline_source"] = source
    latency["headline_mean_ms"] = head.get("mean_ms")
    latency["meets_target"] = head.get("mean_ms") is not None and head["mean_ms"] <= LATENCY_TARGET_MS

    idle: Dict = {"measured": tm.idle_start_t is not None and tm.idle_end_t is not None}
    if idle["measured"]:
        dur = tm.idle_end_t - tm.idle_start_t
        vision_n = len(tm.idle_events)
        game_hits = idle_activations(actions, tm.idle_start_t, tm.idle_end_t) if use_game else []
        count = len(game_hits) if use_game else vision_n
        per_min = count / (dur / 60.0) if dur > 0 else None
        idle.update({
            "duration_s": round(dur, 1),
            "source": "game" if use_game else "vision",
            "activations": count,
            "per_min": round(per_min, 2) if per_min is not None else None,
            "vision_events": vision_n,
            "game_actions": len(game_hits) if use_game else None,
            "meets_target": per_min is not None and per_min <= FALSE_ACTIVATIONS_PER_MIN_TARGET,
            "events": [{k: v for k, v in e.items() if k != "seq"} for e in tm.idle_events],
            "game_events": game_hits,
        })

    return {
        "method": "testing mode: prompted trials + idle period",
        "targets": {"accuracy": ACCURACY_TARGET, "latency_ms": LATENCY_TARGET_MS,
                    "false_activations_per_min": FALSE_ACTIVATIONS_PER_MIN_TARGET},
        "game_connected": use_game,
        "accuracy": acc,
        "latency": latency,
        "idle": idle,
        "trials": [trial_row(t) for t in trials],
        "settings": settings or {},
    }


def _yes(ok: bool) -> str:
    return "yes" if ok else "**no**"


def results_table(report: Dict) -> List[str]:
    """The evaluation table with the Result column filled in."""
    acc, lat, idle = report["accuracy"], report["latency"], report["idle"]
    rows = ["| Metric | Target | Result | Met |", "|---|---|---|---|"]
    if acc.get("n"):
        correct = round(acc["accuracy"] * acc["n"])
        rows.append(f"| Gesture accuracy (%) | 70 or higher | {acc['accuracy'] * 100:.1f} ({correct}/{acc['n']} trials) "
                    f"| {_yes(acc['accuracy'] >= ACCURACY_TARGET)} |")
    else:
        rows.append("| Gesture accuracy (%) | 70 or higher | not measured | |")
    src = lat["headline_source"]
    h = lat[src]
    if h.get("n"):
        what = "gesture onset to key press in game" if src == "game" else "gesture onset to event sent, VISION ONLY (game not connected)"
        rows.append(f"| Input latency (ms) | 300 or less | {h['mean_ms']:.0f} mean, {h['p50_ms']:.0f} median, "
                    f"{h['p95_ms']:.0f} p95 (n={h['n']}; {what}) | {_yes(lat['meets_target'])} |")
    else:
        rows.append("| Input latency (ms) | 300 or less | not measured (no gesture was detected) | |")
    if idle.get("measured"):
        rows.append(f"| False activations (per min) | 5 or less | {idle['per_min']:.1f} ({idle['activations']} in "
                    f"{idle['duration_s']:.0f} s idle, counted from {idle['source']}) | {_yes(idle['meets_target'])} |")
    else:
        rows.append("| False activations (per min) | 5 or less | not measured (idle part skipped) | |")
    rows.append("| User study task success | 4/6 actions completed | from the user study, not this tool | |")
    return rows


def to_markdown(report: Dict) -> str:
    acc, lat, idle = report["accuracy"], report["latency"], report["idle"]
    lines = ["# GestureCraft testing mode results", ""]
    lines += results_table(report)
    lines += ["", f"Game connected: {'yes' if report['game_connected'] else 'no'}"]
    if acc.get("per_class"):
        lines += ["", "## Accuracy by gesture", "", "| Gesture | Recall | Precision | Trials |", "|---|---|---|---|"]
        for lab, m in acc["per_class"].items():
            lines.append(f"| {lab} | {m['recall']:.0%} | {m['precision']:.0%} | {m['support']} |")
        cm = acc["confusion"]
        lines += ["", "Confusion matrix (rows = prompted, columns = recognized):", ""]
        lines.append("| prompted \\ recognized | " + " | ".join(cm["cols"]) + " |")
        lines.append("|---" * (len(cm["cols"]) + 1) + "|")
        for r, row in zip(cm["rows"], cm["matrix"]):
            lines.append(f"| {r} | " + " | ".join(str(v) for v in row) + " |")
    lines += ["", "## Latency (ms)", "", "| Measure | n | mean | median | p95 | max |", "|---|---|---|---|---|---|"]
    names = [("game", "Gesture onset -> key press in game"),
             ("vision", "Gesture onset -> event sent by vision"),
             ("mod_reported", "Mod's own figure (event frame -> key press)"),
             ("processing_per_frame", "Tracking + classification per frame"),
             ("reaction", "Prompt -> gesture onset (human reaction, not latency)")]
    for key, label in names:
        s = lat[key]
        if s.get("n"):
            lines.append(f"| {label} | {s['n']} | {s['mean_ms']:.0f} | {s['p50_ms']:.0f} | {s['p95_ms']:.0f} | {s['max_ms']:.0f} |")
        else:
            lines.append(f"| {label} | 0 | | | | |")
    notes = [t for t in report["trials"] if t["note"]]
    if notes:
        lines += ["", "Trials with notes:", ""]
        lines += [f"- trial {t['trial']} ({t['target']}): {t['note']}" for t in notes]
    if idle.get("measured"):
        lines += ["", "## Idle period", "",
                  f"{idle['duration_s']:.0f} s, {idle['vision_events']} gesture events from vision"
                  + (f", {idle['game_actions']} actions in game" if idle.get("game_actions") is not None else "") + "."]
    lines += ["", "Onset = first camera frame after the prompt in which the classifier saw the prompted gesture. "
              "Hand movement time and camera buffering before the frame is read are not included."]
    return "\n".join(lines) + "\n"


def write_outputs(report: Dict, out_dir: Path, stamp: Optional[str] = None) -> Dict[str, Path]:
    """Writes <stamp>-testmode.md/.json, -trials.csv and -idle.csv. Returns the paths."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    base = out_dir / f"{stamp or time.strftime('%Y%m%d-%H%M%S')}-testmode"
    paths = {"markdown": base.with_suffix(".md"), "json": base.with_suffix(".json"),
             "trials_csv": Path(f"{base}-trials.csv"), "idle_csv": Path(f"{base}-idle.csv")}
    paths["markdown"].write_text(to_markdown(report), encoding="utf-8")
    paths["json"].write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    with open(paths["trials_csv"], "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=TRIAL_COLUMNS)
        w.writeheader()
        w.writerows(report["trials"])
    with open(paths["idle_csv"], "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["source", "t", "event_or_phase", "gesture", "hand", "action"])
        idle = report["idle"]
        for e in idle.get("events", []):
            w.writerow(["vision", e.get("t"), e.get("event"),
                        e.get("gesture") or "swipe_" + str(e.get("direction")), e.get("hand"), ""])
        for a in idle.get("game_events", []):
            w.writerow(["game", a.get("t"), a.get("phase"), a.get("gesture"), a.get("hand"), a.get("action")])
    return paths
