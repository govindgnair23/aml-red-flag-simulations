"""Entry point of the job worker process: ``python -m redflag_sim.app.worker --home <dir>``."""

from __future__ import annotations

import argparse
from pathlib import Path

from redflag_sim.app.jobs import worker_main


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m redflag_sim.app.worker")
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--parent", type=int, default=None)
    parser.add_argument("--poll", type=float, default=1.0)
    args = parser.parse_args(argv)
    worker_main(args.home, poll=args.poll, parent=args.parent)


if __name__ == "__main__":
    main()
