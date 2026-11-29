"""Gesture accuracy testing: offline cross-validation and report writing.

Targets from the evaluation table:
  * gesture accuracy: 70% or higher
  * input latency (gesture -> game input): 300 ms or less
  * false activations: 5 or fewer per minute
  * (user study task success, 4/6 actions, is measured in the user study)

``gesturecraft-vision testmode`` measures the first three in one run; see testmode.py.
"""

from __future__ import annotations

import json
import time
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import numpy as np
from sklearn.model_selection import StratifiedKFold

from .classifier import NONE_LABEL, GestureClassifier
from .dataset import Sample, to_xy

ACCURACY_TARGET = 0.70
FALSE_ACTIVATIONS_PER_MIN_TARGET = 5.0
LATENCY_TARGET_MS = 300.0


def score(y_true: Sequence[str], y_pred: Sequence[str]) -> Dict:
    """Accuracy, per-class precision/recall/F1 and confusion matrix.

    A rejected prediction (``none``) counts as wrong.
    """
    y_true, y_pred = list(y_true), list(y_pred)
    labels = sorted(set(y_true))
    cols = labels + ([NONE_LABEL] if NONE_LABEL in y_pred and NONE_LABEL not in labels else [])
    cols += sorted(set(y_pred) - set(cols))
    idx = {c: i for i, c in enumerate(cols)}
    cm = np.zeros((len(labels), len(cols)), dtype=int)
    for t, p in zip(y_true, y_pred):
        cm[labels.index(t), idx[p]] += 1
    per_class = {}
    for i, lab in enumerate(labels):
        tp = cm[i, idx[lab]]
        support = int(cm[i].sum())
        predicted = int(cm[:, idx[lab]].sum())
        prec = tp / predicted if predicted else 0.0
        rec = tp / support if support else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        per_class[lab] = {
            "precision": round(float(prec), 4),
            "recall": round(float(rec), 4),
            "f1": round(float(f1), 4),
            "support": support,
        }
    n = len(y_true)
    acc = float(sum(t == p for t, p in zip(y_true, y_pred)) / n) if n else 0.0
    return {
        "n": n,
        "accuracy": round(acc, 4),
        "meets_target": acc >= ACCURACY_TARGET,
        "rejected": int(sum(p == NONE_LABEL for p in y_pred)),
        "per_class": per_class,
        "confusion": {"rows": labels, "cols": cols, "matrix": cm.tolist()},
    }


def cross_validate(
    samples: Sequence[Sample],
    folds: int = 5,
    seed: int = 0,
    mirror_left: bool = True,
    rotate: bool = False,
    **clf_kwargs,
) -> Dict:
    """Stratified k-fold accuracy on one set of recordings."""
    X, y = to_xy(samples, mirror_left, rotate)
    _, counts = np.unique(y, return_counts=True)
    folds = int(min(folds, counts.min()))
    if folds < 2:
        raise ValueError("Need at least 2 samples per gesture for cross-validation")
    preds = np.empty(len(y), dtype=object)
    for train, test in StratifiedKFold(folds, shuffle=True, random_state=seed).split(X, y):
        clf = GestureClassifier(**clf_kwargs).fit(X[train], y[train])
        preds[test] = [p.label for p in clf.predict_batch(X[test])]
    report = score(y, preds.tolist())
    report.update({"method": f"{folds}-fold stratified CV", "settings": clf_kwargs})
    return report


def cross_session(
    samples: Sequence[Sample], mirror_left: bool = True, rotate: bool = False, **clf_kwargs
) -> Dict:
    """Leave-one-session-out: train on all other sessions, test on the held-out one.

    Closer to real use than k-fold, because frames from one recording are
    near-duplicates of each other. Needs recordings from 2+ sessions
    (e.g. different days or lighting).
    """
    sessions = sorted({s.session for s in samples})
    if len(sessions) < 2:
        raise ValueError("Need samples from at least two sessions")
    y_true: List[str] = []
    y_pred: List[str] = []
    by_session = {}
    for held in sessions:
        train = [s for s in samples if s.session != held]
        test = [s for s in samples if s.session == held]
        Xtr, ytr = to_xy(train, mirror_left, rotate)
        Xte, yte = to_xy(test, mirror_left, rotate)
        if len(set(ytr)) < 2:
            continue
        preds = [p.label for p in GestureClassifier(**clf_kwargs).fit(Xtr, ytr).predict_batch(Xte)]
        by_session[held] = score(yte, preds)["accuracy"]
        y_true += yte.tolist()
        y_pred += preds
    report = score(y_true, y_pred)
    report.update({"method": "leave-one-session-out", "by_session": by_session, "settings": clf_kwargs})
    return report


def holdout(train: Sequence[Sample], test: Sequence[Sample], **kwargs) -> Dict:
    """Train on one recording set, test on another (e.g. calibration vs. a later test run)."""
    mirror_left = kwargs.pop("mirror_left", True)
    rotate = kwargs.pop("rotate", False)
    Xtr, ytr = to_xy(train, mirror_left, rotate)
    Xte, yte = to_xy(test, mirror_left, rotate)
    clf = GestureClassifier(**kwargs).fit(Xtr, ytr)
    report = score(yte, [p.label for p in clf.predict_batch(Xte)])
    report.update({"method": "holdout", "settings": kwargs})
    return report


def latency_summary(samples_ms: Sequence[float]) -> Dict:
    a = np.asarray(samples_ms, dtype=float)
    if a.size == 0:
        return {"n": 0}
    return {
        "n": int(a.size),
        "mean_ms": round(float(a.mean()), 2),
        "p50_ms": round(float(np.percentile(a, 50)), 2),
        "p95_ms": round(float(np.percentile(a, 95)), 2),
        "max_ms": round(float(a.max()), 2),
    }


def false_activation_rate(activations: int, duration_s: float) -> Dict:
    per_min = activations / (duration_s / 60.0) if duration_s > 0 else float("nan")
    return {
        "activations": activations,
        "duration_s": round(duration_s, 1),
        "per_min": round(per_min, 3),
        "per_5_min": round(per_min * 5, 3),
        "meets_target": per_min <= FALSE_ACTIVATIONS_PER_MIN_TARGET,
    }


def to_markdown(report: Dict, title: str = "Gesture accuracy report") -> str:
    lines = [f"# {title}", ""]
    if "method" in report:
        lines.append(f"Method: {report['method']}  ")
    if "accuracy" in report:
        mark = "meets" if report["meets_target"] else "below"
        lines.append(
            f"Accuracy: **{report['accuracy']:.1%}** on {report['n']} samples "
            f"({mark} the {ACCURACY_TARGET:.0%} target), {report['rejected']} rejected as `none`"
        )
        lines += ["", "| Gesture | Precision | Recall | F1 | Samples |", "|---|---|---|---|---|"]
        for lab, m in report["per_class"].items():
            lines.append(f"| {lab} | {m['precision']:.2f} | {m['recall']:.2f} | {m['f1']:.2f} | {m['support']} |")
        cm = report["confusion"]
        lines += ["", "Confusion matrix (rows = true, columns = predicted):", ""]
        lines.append("| true \\ pred | " + " | ".join(cm["cols"]) + " |")
        lines.append("|---" * (len(cm["cols"]) + 1) + "|")
        for r, row in zip(cm["rows"], cm["matrix"]):
            lines.append(f"| {r} | " + " | ".join(str(v) for v in row) + " |")
    for key in ("by_session", "latency", "idle"):
        if key in report:
            lines += ["", f"{key}: `{json.dumps(report[key])}`"]
    return "\n".join(lines) + "\n"


def write_report(report: Dict, out_dir: Path, name: str, title: Optional[str] = None) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = out_dir / f"{stamp}-{name}"
    base.with_suffix(".json").write_text(json.dumps(report, indent=2, default=str))
    base.with_suffix(".md").write_text(to_markdown(report, title or name))
    return base.with_suffix(".md")


def group_by_label(samples: Sequence[Sample]) -> Dict[str, int]:
    counts: Dict[str, int] = defaultdict(int)
    for s in samples:
        counts[s.label] += 1
    return dict(counts)
