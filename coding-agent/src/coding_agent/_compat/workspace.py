"""Compatibility import for the workspace tools, now grouped in tools/."""

import sys
from .tools import workspace

sys.modules[__name__] = workspace
