"""Analyzer entry point, run by the host as ``python -I -m modushift_python``."""

import sys


def main() -> int:
    # Fail explicitly and keep stdout empty: it is reserved for the response frame.
    print("NOT_IMPLEMENTED", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
