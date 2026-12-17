"""Compatibility entry point for Cortex installations from a checkout."""

from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from brain.mcp_setup import TOOLS, main


if __name__ == "__main__":
    main()
