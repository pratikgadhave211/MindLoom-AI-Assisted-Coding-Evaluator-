"""Compatibility import; implementation is in safety/tool_guardrail.py."""

import sys
from .safety import tool_guardrail as _module

sys.modules[__name__] = _module
