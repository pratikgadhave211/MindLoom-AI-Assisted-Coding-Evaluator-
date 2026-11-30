"""Compatibility import; implementation is in evaluation/predictometer.py."""

import sys
from .evaluation import predictometer as _module

sys.modules[__name__] = _module
