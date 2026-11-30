"""Compatibility import; implementation is in safety/privacy.py."""

import sys
from .safety import privacy as _module

sys.modules[__name__] = _module
