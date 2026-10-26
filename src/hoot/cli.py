"""Command-line entry point. Commands are added in later work items."""

import sys

from hoot import __version__


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args in (["--version"], ["-V"]):
        print(f"hoot {__version__}")
        return 0
    print("usage: hoot --version", file=sys.stderr)
    return 2
