"""Compatibility import; implementation is in safety/pii_recognizers.py."""

import sys
from .safety import pii_recognizers as _module

sys.modules[__name__] = _module
