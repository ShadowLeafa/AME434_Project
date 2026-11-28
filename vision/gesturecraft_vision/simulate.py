"""Fake gesture stream: test the mod and the context resolver without a webcam.

Serves the same protocol as ``gesturecraft-vision run`` (docs/INTERFACE.md, v2)
but the gestures come from typed commands or a script file instead of a
camera. Frames are sent at 30 Hz with correct ``held_ms``, so confirm holds
and the 1 s stop-palm lock work as they would live.

Commands (one per line; ``#`` starts a comment):

  fist | point | palm | open_palm | <any label>   gesture hand makes this gesture
  rest | .                                         gesture hand back to neutral
  cam <gesture> | cam rest                         camera hand gesture
  swipe left | swipe right                         thumb swipe on the gesture hand
  look <x> <y>                                     camera-hand offset (-1..1, +x right, +y down)
  center                                           look 0 0
  hold <gesture> <seconds>                         gesture for N seconds, then rest
  wait <seconds>                                   pause (scripts)
  hide <left|right> | show <left|right>            hand leaves / enters the camera view
  quit
"""

from __future__ import annotations

import sys
import threading
import time
from typing import Callable, Dict, Iterable, List, Optional, TextIO

from .server import GestureServer

NON_ACTION = ("none", "neutral")
ALIASES = {"palm": "open_palm", "rest": "neutral", ".": "neutral", "idle": "neutral"}


def roles_for(camera_hand: str) -> Dict[str, str]:
    if camera_hand == "none":
        return {"left": "gestures", "right": "gestures"}
    return {side: ("camera" if side == camera_hand else "gestures") for side in ("left", "right")}


class _Hand:
    def __init__(self, side: str, role: str, now: float):
        self.side = side
        self.role = role
        self.gesture = "neutral"
        self.since = now
        self.offset = [0.0, 0.0]
        self.visible = True

    def held_ms(self, now: float) -> float:
        return (now - self.since) * 1000.0

    def json(self, now: float) -> Optional[Dict]:
        if not self.visible:
            return None
        return {
            "role": self.role,
            "gesture": self.gesture,
            "held_ms": round(self.held_ms(now), 1),
            "raw": self.gesture,
            "confidence": 1.0,
            "palm": [round(0.5 + self.offset[0] * 0.25, 4), round(0.5 + self.offset[1] * 0.25, 4)],
            "offset": [round(self.offset[0], 4), round(self.offset[1], 4)],
        }


class Simulator:
    """Holds the pretend hands and produces protocol messages. Thread-safe."""

    def __init__(self, send: Callable[[Dict], None], camera_hand: str = "left",
                 clock: Callable[[], float] = time.time):
        self._send = send
        self._clock = clock
        self._lock = threading.Lock()
        self.roles = roles_for(camera_hand)
        now = clock()
        self.hands = {side: _Hand(side, role, now) for side, role in self.roles.items()}
        self.seq = 0
        # the hand that gestures by default: the right one unless it holds the camera
        self.gesture_side = "right" if self.roles["right"] == "gestures" else "left"
        self.camera_side = next((s for s, r in self.roles.items() if r == "camera"), None)

    # ------------------------------------------------------------- commands
    def set_gesture(self, side: str, gesture: str) -> None:
        gesture = ALIASES.get(gesture, gesture)
        with self._lock:
            h = self.hands[side]
            if gesture == h.gesture:
                return
            now = self._clock()
            events = []
            if h.gesture not in NON_ACTION:
                events.append({"event": "end", "gesture": h.gesture, "hand": side, "role": h.role,
                               "held_ms": round(h.held_ms(now), 1)})
            if gesture not in NON_ACTION:
                events.append({"event": "start", "gesture": gesture, "hand": side, "role": h.role,
                               "confidence": 1.0})
            h.gesture = gesture
            h.since = now
            self._emit(events, now)

    def swipe(self, direction: str, side: Optional[str] = None) -> None:
        if direction not in ("left", "right"):
            raise ValueError("swipe direction must be left or right")
        side = side or self.gesture_side
        with self._lock:
            self._emit([{"event": "swipe", "direction": direction, "hand": side,
                         "role": self.hands[side].role}], self._clock())

    def set_offset(self, side: str, x: float, y: float) -> None:
        with self._lock:
            self.hands[side].offset = [float(x), float(y)]

    def set_visible(self, side: str, visible: bool) -> None:
        if not visible:
            self.set_gesture(side, "none")
        with self._lock:
            self.hands[side].visible = visible
        if visible:
            self.set_gesture(side, "neutral")

    def frame(self) -> None:
        with self._lock:
            now = self._clock()
            self._send(self._frame(now))
            self.seq += 1

    # ------------------------------------------------------------- messages
    def _emit(self, events: List[Dict], now: float) -> None:
        for e in events:
            self._send({"type": "event", "seq": self.seq, "t": round(now, 4), **e})
        if events:
            # events come before the frame they belong to
            self._send(self._frame(now))
            self.seq += 1

    def _frame(self, now: float) -> Dict:
        hands = {side: h.json(now) for side, h in self.hands.items()}
        primary = self.hands[self.gesture_side]
        if not primary.visible:
            other = [h for h in self.hands.values() if h.role == "gestures" and h.visible]
            primary = other[0] if other else primary
        cam = self.hands.get(self.camera_side) if self.camera_side else None
        look = None
        if cam is not None and cam.visible:
            look = [round(cam.offset[0], 4), round(cam.offset[1], 4)]
        return {
            "type": "frame",
            "seq": self.seq,
            "t": round(now, 4),
            "gesture": primary.gesture if primary.visible else "none",
            "held_ms": round(primary.held_ms(now), 1) if primary.visible else 0.0,
            "raw": primary.gesture,
            "confidence": 1.0,
            "hand": {"side": primary.side, "handedness": primary.side.capitalize(),
                     "palm": [0.5, 0.5], "offset": primary.offset} if primary.visible else None,
            "hands": hands,
            "look": look,
            "latency_ms": 0.0,
        }

    # ------------------------------------------------------------- command line
    def run_command(self, line: str, sleep: Callable[[float], None] = time.sleep) -> bool:
        """Runs one command. Returns False for ``quit``."""
        line = line.split("#", 1)[0].strip()
        if not line:
            return True
        parts = line.split()
        cmd, args = parts[0].lower(), parts[1:]
        if cmd in ("quit", "exit", "q"):
            return False
        if cmd == "wait":
            sleep(float(args[0]))
        elif cmd == "swipe":
            self.swipe(args[0].lower())
        elif cmd == "look":
            self._need_camera()
            self.set_offset(self.camera_side, float(args[0]), float(args[1]))
        elif cmd == "center":
            self._need_camera()
            self.set_offset(self.camera_side, 0.0, 0.0)
        elif cmd == "cam":
            self._need_camera()
            self.set_gesture(self.camera_side, args[0].lower())
        elif cmd in ("hide", "show"):
            self.set_visible(args[0].lower(), cmd == "show")
        elif cmd in ("left", "right"):
            self.set_gesture(cmd, args[0].lower())
        elif cmd == "hold":
            self.set_gesture(self.gesture_side, args[0].lower())
            sleep(float(args[1]))
            self.set_gesture(self.gesture_side, "neutral")
        elif len(args) == 0:
            self.set_gesture(self.gesture_side, cmd)
        else:
            raise ValueError(f"unknown command: {line}")
        return True

    def _need_camera(self) -> None:
        if self.camera_side is None:
            raise ValueError("no camera hand (started with --camera-hand none)")


def run(args, stdin: TextIO = sys.stdin) -> int:
    gestures = [g.strip() for g in args.gestures.split(",") if g.strip()]
    hello = {
        "profile": "simulator",
        "gestures": gestures,
        "non_action": list(NON_ACTION),
        "swipe": True,
        "roles": roles_for(args.camera_hand),
        "max_hands": 2,
    }
    with GestureServer(args.host, args.port, hello) as server:
        sim = Simulator(server.send, camera_hand=args.camera_hand)
        stop = threading.Event()

        def pump():
            while not stop.is_set():
                sim.frame()
                stop.wait(1 / 30)

        threading.Thread(target=pump, daemon=True).start()
        print(f"Simulated gestures on tcp://{args.host}:{server.port} (camera hand: {args.camera_hand}).",
              flush=True)
        if args.wait_client:
            print("Waiting for a client (start Minecraft or the dry run)...", flush=True)
            while server.client_count == 0:
                time.sleep(0.05)
            time.sleep(0.3)
        lines: Iterable[str]
        if args.script:
            with open(args.script, encoding="utf-8") as fh:
                lines = fh.read().splitlines()
        else:
            print("Type commands (fist, point, palm, rest, swipe left, look 0.3 0, cam fist, hold fist 1.5, quit).",
                  flush=True)
            lines = _prompt_lines(stdin)
        try:
            for line in lines:
                try:
                    if not sim.run_command(line):
                        break
                except (ValueError, IndexError) as e:
                    print(f"  ? {e}", flush=True)
                if args.script and args.echo:
                    print(f"  {line}", flush=True)
            time.sleep(0.2)
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()
    return 0


def _prompt_lines(stdin: TextIO):
    while True:
        if stdin.isatty():
            print("> ", end="", flush=True)
        line = stdin.readline()
        if not line:
            return
        yield line
