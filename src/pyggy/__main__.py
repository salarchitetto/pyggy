"""Entry point: ``python -m pyggy`` or the frozen executable."""

from __future__ import annotations

import sys


def main() -> int:
    if "--self-test" in sys.argv[1:]:
        from pyggy.selftest import run_selftest

        return run_selftest(sys.argv[1:])
    for flag in ("--apply-update", "--verify-update", "--rollback-update"):
        if flag in sys.argv[1:]:
            return _update_mode(flag)

    from pyggy.app import run

    return run(sys.argv)


def _update_mode(flag: str) -> int:
    """The app-update helper modes (pyggy.ui.update_helper). Never opens your data window."""
    args = sys.argv[1:]
    index = args.index(flag)
    if index + 1 >= len(args):
        return 2
    from pyggy.ui import update_helper

    mode = {
        "--apply-update": update_helper.main_apply,
        "--verify-update": update_helper.main_verify,
        "--rollback-update": update_helper.main_rollback,
    }[flag]
    return mode(args[index + 1])


if __name__ == "__main__":
    sys.exit(main())
