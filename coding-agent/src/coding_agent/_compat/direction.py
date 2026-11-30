"""Compatibility import; implementation is in evaluation/direction.py."""

import sys
from .evaluation import direction as _module

sys.modules[__name__] = _module
