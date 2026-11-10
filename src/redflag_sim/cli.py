"""Command line: ``redflag-sim stage-a cards/<flag_id>``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from redflag_sim.stage_a.backends import BACKEND_ENV, BACKENDS, DEFAULT_BACKEND
from redflag_sim.stage_a.pipeline import (
    DETECTOR_ATTEMPTS,
    EXAMPLE_ATTEMPTS,
    run_stage_a,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="redflag-sim")
    commands = parser.add_subparsers(dest="command", required=True)
    stage_a = commands.add_parser("stage-a", help="write examples and a detector for one card")
    stage_a.add_argument("card_dir", type=Path)
    stage_a.add_argument("--detector-attempts", type=int, default=DETECTOR_ATTEMPTS)
    stage_a.add_argument("--example-attempts", type=int, default=EXAMPLE_ATTEMPTS)
    stage_a.add_argument(
        "--reuse-examples", action="store_true",
        help="keep the card's existing examples if they run cleanly",
    )
    stage_a.add_argument("--work-dir", type=Path, default=None)
    stage_a.add_argument(
        "--no-sweep", action="store_true",
        help="skip the variant sweep (for examples whose positive is not parameterized)",
    )
    stage_a.add_argument(
        "--backend", choices=BACKENDS, default=None,
        help=f"author backend (default: ${BACKEND_ENV} or {DEFAULT_BACKEND})",
    )
    args = parser.parse_args(argv)

    result = run_stage_a(
        args.card_dir,
        detector_attempts=args.detector_attempts,
        example_attempts=args.example_attempts,
        reuse_examples=args.reuse_examples,
        work_dir=args.work_dir,
        backend=args.backend,
        sweep=not args.no_sweep,
    )
    verdict = "all examples pass" if result.passed else "needs attention"
    print(
        f"{result.card.id}: {verdict} after {len(result.attempts)} detector attempt(s); "
        f"see {args.card_dir / 'review.md'}"
    )
    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
