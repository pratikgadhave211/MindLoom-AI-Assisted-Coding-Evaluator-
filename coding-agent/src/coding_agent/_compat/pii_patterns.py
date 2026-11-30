"""Compatibility import; implementation is in safety/pii_patterns.py."""

import sys
from .safety import pii_patterns as _module

sys.modules[__name__] = _module
