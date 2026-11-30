"""Compatibility import; implementation is in safety/pii_analyzer.py."""

import sys
from .safety import pii_analyzer as _module

sys.modules[__name__] = _module
