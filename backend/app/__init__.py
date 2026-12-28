"""VaxReach backend package.

The model code lives in the top-level ``ml`` package (shared with the notebook
and the training script). When the backend is started from inside ``backend/``
the repository root is not on ``sys.path`` yet, so it is added here.
"""

import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

if importlib.util.find_spec("ml") is None:
    sys.path.insert(0, str(REPO_ROOT))

__version__ = "1.0.0"
