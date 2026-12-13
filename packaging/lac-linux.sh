#!/usr/bin/env python3
"""Run LAC Linux from an installed location."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "lib", "lac-linux", "src"))

from lac_linux.main import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
