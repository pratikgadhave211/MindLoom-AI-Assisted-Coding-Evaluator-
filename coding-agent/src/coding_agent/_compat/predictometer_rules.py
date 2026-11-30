"""Compatibility import; implementation is in evaluation/predictometer_rules.py."""

import sys
from .evaluation import predictometer_rules as _module

sys.modules[__name__] = _module
