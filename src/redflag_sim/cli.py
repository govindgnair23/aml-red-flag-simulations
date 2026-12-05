"""Command line: ``redflag-sim app``, ``stage-a cards/<flag_id>``, ``intake <file>``, ``eval-routing``, ``run``."""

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
    evaluation = commands.add_parser(
        "eval-routing", help="score triage routing on the labelled set (live model calls; developer only)")
    evaluation.add_argument("--router", choices=ROUTER_CHOICES, default="model",
                            help="which routing backend to score")
    evaluation.add_argument("--backend", choices=BACKENDS, default=None, help="author backend for the model router")
    evaluation.add_argument("--set", dest="labelled", type=Path, default=None, help="labelled set (YAML)")
    evaluation.add_argument("--out", type=Path, default=Path("runtime") / "eval", help="where to write the report")
    run = commands.add_parser(
        "run", help="generate a Stage B run from a run spec (live model calls; developer only)")
    run.add_argument("spec", type=Path, help="run spec (JSON: run_id, flag_ids, n_episodes, period, seed, ...)")
    run.add_argument("--run-dir", type=Path, default=None, help="default: <app home>/runs/stage_b_<run_id>")
    run.add_argument("--backend", choices=BACKENDS, default=None)
    run.add_argument("--segments", default=None,
                     help="approved customer segments to draw customers from: id[,id] (checked as in the app)")
    run.add_argument("--leave-out", action="append", default=[], metavar="FLAG=SEGMENT[,SEGMENT]",
                     help="keep a red flag out of these segments (repeatable)")
    app = commands.add_parser("app", help="start the local app and open it in the browser")
    app.add_argument("--no-browser", action="store_true", help="do not open a browser window")
    args = parser.parse_args(argv)

    if args.command == "app":
        from redflag_sim.app.launcher import launch

        launch(open_browser=not args.no_browser, ask_key=True)
        return 0
    if args.command == "intake":
        return _intake(args)
    if args.command == "eval-routing":
        return _eval_routing(args)
    if args.command == "run":
        return _run_stage_b(args)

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


ROUTER_CHOICES = ("model", "jev", "both")


def _routers(choice: str, backend: str | None) -> list:
    """Routers to score. Jev is scored on its own (no fallback), so its failures count as errors."""
    from redflag_sim.intake.routing import ModelRouter
    from redflag_sim.stage_a.backends import make_backend, router_model_spec

    routers = []
    if choice in ("model", "both"):
        routers.append(ModelRouter(make_backend(backend, spec=router_model_spec())))
    if choice in ("jev", "both"):
        from redflag_sim.intake.jev import KEY_ENV, JevRouter

        jev = JevRouter.from_env()
        if not jev.api_key:
            raise SystemExit(f"eval-routing --router {choice}: {KEY_ENV} is not set")
        routers.append(jev)
    return routers


def _eval_routing(args: argparse.Namespace) -> int:
    from datetime import datetime

    from redflag_sim.intake.evaluate import LABELLED_SET, load_labelled, report, run

    labelled = load_labelled(args.labelled or LABELLED_SET)
    if labelled.status != "confirmed":
        print("warning: the labelled set is not confirmed yet; the result is not a baseline", file=sys.stderr)
    out: Path = args.out
    today = datetime.now().astimezone().date().isoformat()
    results = [run(labelled.flags, router, out / f"work-{today}" / str(i),
                   progress=lambda m: print(m, file=sys.stderr))
               for i, router in enumerate(_routers(args.router, args.backend))]
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"routing-{today}.md"
    path.write_text(report(results, labelled, today), encoding="utf-8")
    for r in results:
        print(f"{r.backend}: primary {r.primary_accuracy:.1%}, missed {r.missed_rate:.1%}, "
              f"Brier {r.brier:.4f}, errors {len(r.errors)}")
    print(f"report: {path}")
    return 0


def _intake(args: argparse.Namespace) -> int:
    from redflag_sim.cards import dump_card
    from redflag_sim.intake import author_cards, pdf_pages, split_statements
    from redflag_sim.intake.extract import document_text
    from redflag_sim.intake.routing import ModelRouter
    from redflag_sim.stage_a.backends import make_backend, router_model_spec

    source: Path = args.source
    if source.suffix.lower() == ".pdf":
        document = document_text(pages=pdf_pages(source))
    else:
        document = document_text(text=source.read_text(encoding="utf-8"))
    backend = make_backend(args.backend)
    out: Path = args.out
    statements = split_statements(document, backend, out / "split")
    items = author_cards(statements, backend, out / "authors", document=args.document or source.name,
                         router=ModelRouter(make_backend(args.backend, spec=router_model_spec())))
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


def _run_stage_b(args: argparse.Namespace) -> int:
    """Stage B from the command line, under the same guards as the app: a confirmed institution
    profile and cards approved in the app (``list_approved_cards``). The run is recorded in the
    app's ``runs`` table, so the app lists it."""
    import json

    from redflag_sim.app.service import AppError, Service, list_approved_cards
    from redflag_sim.app.store import AppPaths, Store
    from redflag_sim.institution_runtime import active_profile
    from redflag_sim.stage_a.backends import BackendError, make_backend
    from redflag_sim.stage_b.accept import ApprovedDetector
    from redflag_sim.stage_b.pipeline import RunError, run_stage_b
    from redflag_sim.stage_b.spec import RunSpec

    paths = AppPaths.default()
    if not Store(paths.db).setting("institution_confirmed", False):
        print("Confirm the institution settings in the app (Institution page) before running Stage B.")
        return 2
    spec = RunSpec.from_dict(json.loads(args.spec.read_text(encoding="utf-8")))
    approved = [ApprovedDetector.from_approved(a) for a in list_approved_cards(paths)]
    run_dir = (args.run_dir or paths.runs / f"stage_b_{spec.run_id}").expanduser().resolve()
    if not run_dir.is_relative_to(Path.home().resolve()):
        # The sandboxes deny model code reads under the home folder only; run data (answer files,
        # detector results) must stay where they can't be read.
        print(f"The run directory must be inside your home folder: {run_dir}")
        return 2
    service = Service(paths)
    try:
        spec, segments, left_out = _cli_segments(args, spec, service, run_dir, {a.flag_id for a in approved})
    except AppError as exc:
        print(f"Can't run: {exc}")
        return 2
    backend = make_backend(args.backend)
    service.record_cli_run(spec, run_dir, left_out)  # so the app's Results page lists CLI runs too
    try:
        result = run_stage_b(spec, approved, backend, run_dir, institution=active_profile(paths),
                             model=getattr(backend, "spec", "") or "", backend=backend.label, on_progress=print,
                             unavailable=service.unrunnable_cards(), segments=segments, left_out=left_out)
    except RunError as exc:
        service.end_cli_run(spec.run_id, "failed", f"This run can't go on: {exc}.")
        print(f"Can't run: {exc}")
        return 2
    except BackendError as exc:
        service.end_cli_run(spec.run_id, "stopped", f"The model call failed: {exc}. Run the same command again "
                                                    "to resume; finished episodes are kept.")
        print(f"The model call failed: {exc}\nRun the same command again to resume; finished episodes are kept.")
        return 1
    except BaseException:
        service.end_cli_run(spec.run_id, "stopped", "The command was stopped during this run. Run the same "
                                                    "command again to resume; finished episodes are kept.")
        raise
    service.finish_run(spec.run_id, result)
    print(f"{spec.run_id}: {result.status}, {len(result.accepted)} of {len(result.records)} episodes; "
          f"see {(result.bundle_dir or run_dir) / 'report.md'}")
    return 0 if result.status != "failed" else 1


def _cli_segments(args: argparse.Namespace, spec, service, run_dir: Path, approved: set[str]):
    """The spec naming its segments, the run's segment templates and ``left_out``, under the app's
    gate (``segment_run_gate``).

    The returned spec carries the templates' refs (sorted by id, as ``run_stage_b`` pins them), so
    the app records the same spec the run pins and can resume it.

    ``--segments`` uses the approved versions and needs their passed check (the CLI never starts
    one: open the app). Without it, a spec naming segments is a resume: the versions pinned in
    the run directory are used, with its pinned ``left_out``.
    """
    import json

    from redflag_sim.app.service import AppError

    left_out: dict[str, list[str]] = {}
    for item in args.leave_out:
        flag, _, ids = item.partition("=")
        if not flag or not ids:
            raise AppError(f"--leave-out takes FLAG=SEGMENT[,SEGMENT], got {item!r}")
        left_out.setdefault(flag.strip(), []).extend(s.strip() for s in ids.split(",") if s.strip())
    if args.segments is not None:
        ids = [s.strip() for s in args.segments.split(",") if s.strip()]
        flags = [f for f in spec.flag_ids if f in approved]  # others are left out by the run's guard
        templates, left = service.segment_run_gate(flags, ids, left_out, start_missing=False)
        if templates and not spec.segments:
            from dataclasses import replace

            from redflag_sim.stage_b.spec import SegmentRef

            refs = tuple(SegmentRef(t.segment_id, t.version, t.sha256())
                         for t in sorted(templates, key=lambda t: t.segment_id))
            spec = replace(spec, segments=refs)
        return spec, templates, left
    if spec.segments:
        if not (run_dir / "segments.json").is_file():
            raise AppError("this run spec names segments; choose them with --segments so they are checked")
        from redflag_sim.stage_b.pipeline import left_out_record

        pinned = run_dir / "left_out.json"
        left = json.loads(pinned.read_text(encoding="utf-8")) if pinned.is_file() else {}
        if args.leave_out and left_out_record(left_out) != left:
            raise AppError("this run was started with other --leave-out choices; resume it without --leave-out "
                           "or with the same ones")
        return spec, service.pinned_segments(spec.segments), left
    if left_out:
        raise AppError("--leave-out needs --segments")
    return spec, [], {}


if __name__ == "__main__":
    sys.exit(main())
