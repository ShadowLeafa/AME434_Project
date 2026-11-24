"""k-NN gesture classifier trained on a user's own samples.

scikit-learn k-NN with feature standardization. It adds an open-set
"reject" step: a pose that is far from every recorded sample is reported as
``none`` instead of being forced into the nearest class. This is what keeps
idle hand movement from firing actions.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

import numpy as np
from sklearn.metrics.pairwise import euclidean_distances
from sklearn.neighbors import KNeighborsClassifier
from sklearn.preprocessing import StandardScaler

NONE_LABEL = "none"  # no hand, or a pose not close to any trained gesture
NEUTRAL_LABEL = "neutral"  # optional trained "resting hand" class; never an action

MODEL_FORMAT_VERSION = 1


@dataclass
class Prediction:
    label: str  # gesture label, or NONE_LABEL when rejected
    confidence: float  # distance-weighted vote share of the winning label, 0..1
    distance: float  # mean distance to the k nearest samples of that label (scaled space)
    raw_label: str  # best label before rejection, useful for debugging/analysis


class GestureClassifier:
    """k-nearest-neighbour classifier with distance-based rejection.

    Parameters
    ----------
    k:
        Neighbours to vote. Capped by the smallest class size so it works with
        the 10-20 samples per gesture the calibration records.
    reject_factor:
        Multiplier on each class's typical within-class spread. A query whose
        mean neighbour distance exceeds ``reject_factor * spread`` is rejected.
        Lower = stricter (fewer false activations, more misses). ``0`` disables.
    reject_percentile:
        Percentile of within-class neighbour distances used as the "spread".
    reject_margin:
        Floor on the rejection limit, as a fraction of the typical distance
        from a class to its nearest other class. Calibration samples are often
        near-duplicates (the user holds still), which makes the spread tiny;
        without this floor almost every live frame would be rejected.
    max_per_class:
        Cap on stored samples per gesture. Larger recordings are thinned
        evenly (keeping every round/position) so prediction stays well under
        a millisecond per hand. ``0`` = no cap.
    """

    def __init__(
        self,
        k: int = 5,
        reject_factor: float = 2.0,
        reject_percentile: float = 95.0,
        reject_margin: float = 0.6,
        max_per_class: int = 400,
    ):
        self.k = k
        self.reject_factor = reject_factor
        self.reject_percentile = reject_percentile
        self.reject_margin = reject_margin
        self.max_per_class = max_per_class
        self._scaler: Optional[StandardScaler] = None
        self._knn: Optional[KNeighborsClassifier] = None
        self._X: Optional[np.ndarray] = None
        self._y: Optional[np.ndarray] = None
        self.thresholds: Dict[str, float] = {}
        self.meta: dict = {}
        self._class_pts: Dict[str, np.ndarray] = {}

    # ------------------------------------------------------------------ fit
    @property
    def labels(self) -> List[str]:
        return [] if self._y is None else sorted(set(self._y.tolist()))

    @property
    def is_fitted(self) -> bool:
        return self._knn is not None

    def fit(self, X: np.ndarray, y: Sequence[str]) -> "GestureClassifier":
        X = np.asarray(X, dtype=np.float32)
        y = np.asarray(list(y))
        if len(X) != len(y) or len(X) == 0:
            raise ValueError("X and y must be non-empty and the same length")
        labels, counts = np.unique(y, return_counts=True)
        if len(labels) < 2:
            raise ValueError("Need samples of at least two gestures to train")
        if NONE_LABEL in labels:
            raise ValueError(f"'{NONE_LABEL}' is reserved; use '{NEUTRAL_LABEL}' for a rest pose")

        if self.max_per_class and counts.max() > self.max_per_class:
            keep = []
            for label in labels:
                idx = np.flatnonzero(y == label)
                if len(idx) > self.max_per_class:
                    idx = idx[np.linspace(0, len(idx) - 1, self.max_per_class).round().astype(int)]
                keep.append(idx)
            keep = np.sort(np.concatenate(keep))
            X, y = X[keep], y[keep]
            labels, counts = np.unique(y, return_counts=True)

        self._X, self._y = X, y
        self._scaler = StandardScaler().fit(X)
        Xs = self._scaler.transform(X)
        k = max(1, min(self.k, int(counts.min())))
        self._knn = KNeighborsClassifier(n_neighbors=k, weights="distance", algorithm="brute").fit(Xs, y)
        self._k_eff = k
        self._class_pts = {str(c): Xs[y == c] for c in labels}
        self.thresholds = self._fit_thresholds(Xs, y)
        return self

    def _fit_thresholds(self, Xs: np.ndarray, y: np.ndarray) -> Dict[str, float]:
        """Per-class rejection limit on the mean distance to the k nearest samples.

        limit = max(reject_factor * spread, reject_margin * separation), where
        spread is the leave-one-out within-class neighbour distance (percentile)
        and separation is the median distance to the nearest other-class sample.
        """
        thresholds = {}
        d_all = euclidean_distances(Xs)  # N x N, without an N x N x D temporary
        for label in np.unique(y):
            mask = y == label
            d = d_all[np.ix_(mask, mask)].copy()
            np.fill_diagonal(d, np.inf)
            kk = min(self._k_eff, int(mask.sum()) - 1)
            spread = (
                float(np.percentile(np.sort(d, axis=1)[:, :kk].mean(axis=1), self.reject_percentile))
                if kk >= 1
                else 0.0
            )
            separation = float(np.median(d_all[np.ix_(mask, ~mask)].min(axis=1)))
            thresholds[str(label)] = max(self.reject_factor * spread, self.reject_margin * separation)
        return thresholds

    # -------------------------------------------------------------- predict
    def predict(self, features: np.ndarray) -> Prediction:
        return self.predict_batch(np.asarray(features)[None, :])[0]

    def predict_batch(self, X: np.ndarray) -> List[Prediction]:
        if not self.is_fitted:
            raise RuntimeError("Classifier is not trained")
        Xs = self._scaler.transform(np.asarray(X, dtype=np.float32))
        proba = self._knn.predict_proba(Xs)
        classes = self._knn.classes_
        out = []
        for row, xs in zip(proba, Xs):
            best = int(np.argmax(row))
            label = str(classes[best])
            dist = self._mean_class_distance(xs, label)
            rejected = self.reject_factor > 0 and dist > self.thresholds.get(label, np.inf)
            out.append(
                Prediction(
                    label=NONE_LABEL if rejected else label,
                    confidence=0.0 if rejected else float(row[best]),
                    distance=float(dist),
                    raw_label=label,
                )
            )
        return out

    def _mean_class_distance(self, xs: np.ndarray, label: str) -> float:
        pts = self._class_pts[label]
        d = np.sort(np.linalg.norm(pts - xs, axis=1))
        return float(d[: self._k_eff].mean())

    # ----------------------------------------------------------- save/load
    def save(self, path: Path, extra: Optional[dict] = None) -> None:
        """Save training samples + settings. Loading refits (takes milliseconds).

        Stored as .npz (no pickle) so the file is safe to share between teammates.
        """
        if self._X is None:
            raise RuntimeError("Nothing to save; call fit() first")
        meta = {
            "format_version": MODEL_FORMAT_VERSION,
            "k": self.k,
            "reject_factor": self.reject_factor,
            "reject_percentile": self.reject_percentile,
            "reject_margin": self.reject_margin,
            "max_per_class": self.max_per_class,
            "extra": extra or {},
        }
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as fh:
            np.savez_compressed(fh, X=self._X, y=self._y.astype(str), meta=json.dumps(meta))

    @classmethod
    def load(cls, path: Path) -> "GestureClassifier":
        with np.load(Path(path), allow_pickle=False) as data:
            meta = json.loads(str(data["meta"]))
            clf = cls(
                k=meta["k"],
                reject_factor=meta["reject_factor"],
                reject_percentile=meta["reject_percentile"],
                reject_margin=meta.get("reject_margin", 0.6),
                max_per_class=meta.get("max_per_class", 400),
            )
            clf.meta = meta
            return clf.fit(data["X"], data["y"].tolist())


def train_from_samples(
    features: Iterable[np.ndarray], labels: Iterable[str], **kwargs
) -> GestureClassifier:
    return GestureClassifier(**kwargs).fit(np.stack(list(features)), list(labels))
