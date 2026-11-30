"""Compatibility import; implementation is in evaluation/submission_tests.py."""

import sys
from .evaluation import submission_tests as _module

sys.modules[__name__] = _module
