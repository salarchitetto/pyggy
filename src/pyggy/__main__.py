"""Entry point: ``python -m pyggy`` or the frozen executable."""

from __future__ import annotations

import sys


def main() -> int:
    if "--self-test" in sys.argv[1:]:
        from pyggy.selftest import run_selftest

        return run_selftest(sys.argv[1:])

    from pyggy.app import run

    return run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
