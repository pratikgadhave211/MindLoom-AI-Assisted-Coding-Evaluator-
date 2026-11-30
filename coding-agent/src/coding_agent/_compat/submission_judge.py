"""Compatibility import; implementation is in evaluation/submission_judge.py."""

import sys
from .evaluation import submission_judge as _module

sys.modules[__name__] = _module
