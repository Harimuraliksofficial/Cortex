"""Compatibility entry point for Cortex installations from a checkout."""

import json
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from brain.cortex_prompt import lookup, main


if __name__ == "__main__":
    print(json.dumps(main()))
