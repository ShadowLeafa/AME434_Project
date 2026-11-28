from pathlib import Path

import numpy as np
import pytest

from gesturecraft_vision.dataset import Sample
from gesturecraft_vision.synthetic import make_dataset

FIXTURES = Path(__file__).parent / "fixtures"


def synthetic_samples(per_class=15, seed=0, session="s1"):
    lms, labels = make_dataset(per_class, seed=seed)
    return [Sample(lab, lm.tolist(), "Right", session, float(i)) for i, (lm, lab) in enumerate(zip(lms, labels))]


@pytest.fixture
def samples():
    return synthetic_samples()


@pytest.fixture
def rng():
    return np.random.default_rng(42)
