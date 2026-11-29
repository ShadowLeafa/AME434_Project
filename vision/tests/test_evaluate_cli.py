import json

import pytest

from gesturecraft_vision import cli
from gesturecraft_vision.dataset import Profile, append_samples, load_samples
from gesturecraft_vision.evaluate import (
    cross_session,
    cross_validate,
    false_activation_rate,
    holdout,
    score,
    to_markdown,
    write_report,
)

from .conftest import synthetic_samples


def test_score_counts_rejections_as_wrong():
    r = score(["a", "a", "b", "b"], ["a", "none", "b", "a"])
    assert r["accuracy"] == 0.5
    assert r["rejected"] == 1
    assert r["confusion"]["cols"] == ["a", "b", "none"]
    assert r["confusion"]["matrix"] == [[1, 0, 1], [1, 1, 0]]
    assert r["per_class"]["a"]["recall"] == 0.5


def test_cross_validate_and_session(samples):
    r = cross_validate(samples, folds=5)
    assert r["accuracy"] >= 0.9 and r["meets_target"]
    two = samples + synthetic_samples(15, seed=9, session="s2")
    r2 = cross_session(two)
    assert set(r2["by_session"]) == {"s1", "s2"}
    assert r2["n"] == len(two)
    r3 = holdout(samples, synthetic_samples(10, seed=11))
    assert r3["accuracy"] >= 0.9


def test_cross_session_needs_two_sessions(samples):
    with pytest.raises(ValueError):
        cross_session(samples)


def test_false_activation_rate():
    assert false_activation_rate(0, 300)["meets_target"]
    r = false_activation_rate(3, 600)
    assert r["per_min"] == 0.3 and r["per_5_min"] == 1.5 and r["meets_target"]
    assert false_activation_rate(5, 60)["meets_target"]  # 5 per minute is still within target
    assert not false_activation_rate(60, 600)["meets_target"]


def test_report_files(tmp_path, samples):
    path = write_report(cross_validate(samples), tmp_path, "cv")
    assert path.exists() and path.with_suffix(".json").exists()
    assert "Confusion matrix" in path.read_text()


def test_dataset_round_trip(tmp_path, samples):
    p = tmp_path / "x.jsonl"
    append_samples(p, samples[:5])
    append_samples(p, samples[5:7])
    back = load_samples(p)
    assert [s.label for s in back] == [s.label for s in samples[:7]]
    assert len(back[0].landmarks) == 21


def test_cli_train_and_evaluate(tmp_path, capsys):
    prof = Profile("tester", tmp_path)
    append_samples(prof.samples_path, synthetic_samples(12))
    assert cli.main(["train", "--profile", "tester", "--home", str(tmp_path)]) == 0
    assert prof.model_path.exists()
    assert cli.main(["evaluate", "--profile", "tester", "--home", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "Accuracy" in out
    assert list(prof.reports_dir.glob("*-offline-cv.json"))
