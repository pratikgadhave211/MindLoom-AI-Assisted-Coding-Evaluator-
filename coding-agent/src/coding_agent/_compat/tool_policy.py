"""Compatibility import; implementation is in safety/tool_policy.py."""

import sys
from .safety import tool_policy as _module

sys.modules[__name__] = _module
