"""Compatibility import; implementation is in evaluation/submission_snapshot.py."""

import sys
from .evaluation import submission_snapshot as _module

sys.modules[__name__] = _module
