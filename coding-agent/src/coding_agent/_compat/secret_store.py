"""Compatibility import; implementation is in safety/secret_store.py."""

import sys
from .safety import secret_store as _module

sys.modules[__name__] = _module
