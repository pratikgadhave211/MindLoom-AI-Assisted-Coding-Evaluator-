"""Compatibility import; implementation is in evaluation/submissions.py."""

import sys
from .evaluation import submissions as _module

sys.modules[__name__] = _module
