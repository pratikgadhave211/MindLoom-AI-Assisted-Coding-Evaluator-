"""Compatibility import; implementation is in safety/pii_model.py."""

import sys
from .safety import pii_model as _module

sys.modules[__name__] = _module
