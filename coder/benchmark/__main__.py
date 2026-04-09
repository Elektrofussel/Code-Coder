from __future__ import annotations

import sys

from ..orchestration.cli import build_parser
from . import main as benchmark_main


def main() -> None:
    parser = build_parser()
    args = parser.parse_args(["benchmark", *sys.argv[1:]])
    raise SystemExit(benchmark_main(args))


if __name__ == "__main__":
    main()
