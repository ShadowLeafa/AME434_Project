"""GestureCraft vision & ML: MediaPipe hand tracking + k-NN gesture recognition.

The rest of GestureCraft (Fabric mod, context resolver, overlay) consumes this
module's output over a local TCP socket; see docs/INTERFACE.md.
"""

import os as _os

# Must be set before OpenCV is first imported: stops Windows' Media Foundation
# camera backend from taking 30 s+ (or hanging) when opening some webcams.
_os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")

from .classifier import NEUTRAL_LABEL, NONE_LABEL, GestureClassifier, Prediction
from .features import FEATURE_DIM, extract_features
from .server import DEFAULT_PORT, PROTOCOL_VERSION, GestureServer

__version__ = "0.1.0"

__all__ = [
    "DEFAULT_PORT",
    "FEATURE_DIM",
    "GestureClassifier",
    "GestureServer",
    "NEUTRAL_LABEL",
    "NONE_LABEL",
    "PROTOCOL_VERSION",
    "Prediction",
    "extract_features",
]
