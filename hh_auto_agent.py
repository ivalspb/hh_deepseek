"""Entry point for running the application from sources.

Usage:
    python hh_auto_agent.py            # GUI
    python hh_auto_agent.py --worker   # headless worker (Task Scheduler)
"""
from __future__ import annotations

import sys

from src.main import main

if __name__ == "__main__":
    sys.exit(main())
