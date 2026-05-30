"""Pytest setup: put the project root on the import path.

With this in place the tests can ``import config`` and ``from src import ...``
no matter where pytest is launched from.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
