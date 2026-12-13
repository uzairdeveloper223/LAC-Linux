"""Entry point."""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    from .app import LacApplication

    app = LacApplication()
    return app.run(argv if argv is not None else sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
