"""Compatibility import; implementation is in safety/input_guardrail.py."""

import sys
from .safety import input_guardrail as _module

sys.modules[__name__] = _module
