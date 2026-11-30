"""Compatibility import; implementation is in evaluation/submission_evidence.py."""

import sys
from .evaluation import submission_evidence as _module

sys.modules[__name__] = _module
