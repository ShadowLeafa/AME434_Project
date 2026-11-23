"""Recorded gesture samples and per-user profile folders.

Samples are stored as JSON Lines with the *raw* landmarks, so the feature
extraction can change later without re-recording anyone. One line = one
frame of one hand.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

from .features import extract_features

DEFAULT_HOME = Path(os.environ.get("GESTURECRAFT_HOME", Path.home() / ".gesturecraft"))


@dataclass
class Sample:
    label: str
    landmarks: List[List[float]]  # 21 x [x, y, z]
    handedness: str = "Right"
    session: str = ""
    t: float = 0.0
    meta: Dict = field(default_factory=dict)

    @property
    def array(self) -> np.ndarray:
        return np.asarray(self.landmarks, dtype=np.float32)


def append_samples(path: Path, samples: Iterable[Sample]) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(path, "a", encoding="utf-8") as fh:
        for s in samples:
            d = asdict(s)
            d["landmarks"] = [[round(float(v), 5) for v in p] for p in s.landmarks]
            fh.write(json.dumps(d) + "\n")
            n += 1
    return n


def load_samples(paths: Sequence[Path] | Path) -> List[Sample]:
    """Load one or more .jsonl files (or folders containing them)."""
    if isinstance(paths, (str, Path)):
        paths = [paths]
    files: List[Path] = []
    for p in map(Path, paths):
        files.extend(sorted(p.glob("*.jsonl")) if p.is_dir() else [p])
    out = []
    for f in files:
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    out.append(Sample(**json.loads(line)))
    return out


def to_xy(
    samples: Sequence[Sample], mirror_left: bool = True, rotate: bool = False
) -> Tuple[np.ndarray, np.ndarray]:
    X = np.stack([extract_features(s.array, s.handedness, mirror_left, rotate) for s in samples])
    y = np.array([s.label for s in samples])
    return X, y


class Profile:
    """A user's folder: recorded samples, trained model, and settings.

    Layout::

        <home>/<name>/samples.jsonl   calibration recordings
        <home>/<name>/model.npz       trained k-NN (refit from samples on load)
        <home>/<name>/settings.json   neutral palm position, feature options
        <home>/<name>/reports/        accuracy test results
    """

    def __init__(self, name: str = "default", home: Optional[Path] = None):
        self.name = name
        self.dir = Path(home or DEFAULT_HOME) / name

    @property
    def samples_path(self) -> Path:
        return self.dir / "samples.jsonl"

    @property
    def model_path(self) -> Path:
        return self.dir / "model.npz"

    @property
    def settings_path(self) -> Path:
        return self.dir / "settings.json"

    @property
    def reports_dir(self) -> Path:
        return self.dir / "reports"

    def load_settings(self) -> Dict:
        defaults = {"neutral_palm": [0.5, 0.5], "mirror_left": True, "rotate": False}
        if self.settings_path.exists():
            defaults.update(json.loads(self.settings_path.read_text()))
        return defaults

    def save_settings(self, settings: Dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self.settings_path.write_text(json.dumps(settings, indent=2))
