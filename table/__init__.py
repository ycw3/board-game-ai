"""A shared game table: big screen, phones for private cards, and Claude Code as the host."""

import sys

if sys.version_info < (3, 11):
    sys.exit(
        "The game table needs Python 3.11 or newer, but this is Python %d.%d.\n"
        "Create a virtual environment with a newer version, for example: python3.11 -m venv .venv"
        % sys.version_info[:2]
    )
