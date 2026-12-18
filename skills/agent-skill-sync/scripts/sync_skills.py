#!/usr/bin/env python3
"""Backward-compatible wrapper delegating to skill_manager.py."""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from skill_manager import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
