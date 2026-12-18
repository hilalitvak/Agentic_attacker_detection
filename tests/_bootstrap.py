"""Shared path setup so tests import the skill modules + fixtures."""
import os, sys
_HERE = os.path.dirname(os.path.abspath(__file__))
for p in (_HERE, os.path.join(_HERE, "..", "skill", "scripts")):
    if p not in sys.path:
        sys.path.insert(0, p)


class SkipTest(Exception):
    """Raised to skip a test (runner reports SKIP; pytest uses pytest.skip)."""


def skip(reason):
    try:
        import pytest
        pytest.skip(reason)
    except ImportError:
        raise SkipTest(reason)
