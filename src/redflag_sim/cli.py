"""Command line: ``redflag-sim app``, ``redflag-sim stage-a cards/<flag_id>``, ``redflag-sim intake <file>``."""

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
    intake = commands.add_parser("intake", help="draft cards from a text or PDF file (live model calls)")
    intake.add_argument("source", type=Path, help="a .pdf or text file")
    intake.add_argument("--document", default=None, help="document name for citations (default: file name)")
    intake.add_argument("--out", type=Path, default=Path("runtime") / "intake", help="where to write drafts")
    intake.add_argument("--backend", choices=BACKENDS, default=None)
    app = commands.add_parser("app", help="start the local app and open it in the browser")
    app.add_argument("--no-browser", action="store_true", help="do not open a browser window")
    args = parser.parse_args(argv)

    if args.command == "app":
        from redflag_sim.app.launcher import launch

        launch(open_browser=not args.no_browser, ask_key=True)
        return 0
    if args.command == "intake":
        return _intake(args)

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



def _intake(args: argparse.Namespace) -> int:
    from redflag_sim.cards import dump_card
    from redflag_sim.intake import author_cards, pdf_pages, split_statements
    from redflag_sim.intake.extract import document_text
    from redflag_sim.intake.routing import ModelRouter
    from redflag_sim.stage_a.backends import make_backend

    source: Path = args.source
    if source.suffix.lower() == ".pdf":
        document = document_text(pages=pdf_pages(source))
    else:
        document = document_text(text=source.read_text(encoding="utf-8"))
    backend = make_backend(args.backend)
    out: Path = args.out
    statements = split_statements(document, backend, out / "split")
    items = author_cards(statements, backend, out / "authors", document=args.document or source.name,
                         router=ModelRouter(backend))
    for item in items:
        # Developer CLI: the internal tags are printed here; the app never shows them.
        tags = " ".join(f"{t.code}:{t.probability:.2f}" for t in item.routing.tags) if item.routing else "-"
        line = f"{item.statement.id} [{item.status}; {tags}] {item.statement.text[:80]}"
        if item.card is not None:
            (out / "cards").mkdir(parents=True, exist_ok=True)
            dump_card(item.card, out / "cards" / f"{item.card.id}.yaml")
            line += f" -> {item.card.id}"
        print(f"{line}\n    {item.reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
