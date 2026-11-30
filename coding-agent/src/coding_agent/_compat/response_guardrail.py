"""Compatibility import; implementation is in safety/response_guardrail.py."""

import sys
from .safety import response_guardrail as _module

sys.modules[__name__] = _module
