"""Routing evaluation metrics, checked against hand-computed values (Unit 1)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from redflag_sim.intake.evaluate import (
    LABELLED_SET,
    EvaluationError,
    LabelledFlag,
    LabelledSet,
    TagCounts,
    load_labelled,
    report,
    run,
    score,
)
from redflag_sim.intake.routing import TAGS, Routing, RoutingError, Tag


def _flag(fid: str, primary: str, required: set[str] | None = None, acceptable: set[str] | None = None):
    return LabelledFlag(fid, f"statement {fid}", "p. 1", "doc", primary,
                        frozenset(required or {primary}), frozenset(acceptable or ()))


FLAGS = [
    _flag("a", "1A"),
    _flag("b", "2A", {"2A", "5A"}),
    _flag("c", "8"),
    _flag("d", "3B", acceptable={"4A"}),
    _flag("e", "1D"),
    _flag("f", "7"),
]


def _routing(*tags: tuple[str, float]) -> Routing:
    return Routing([Tag(c, p) for c, p in tags], "reason")


ROUTINGS = {
    "a": _routing(("1A", 0.9)),
    "b": _routing(("2A", 0.8), ("1A", 0.3)),   # misses required 5A
    "c": _routing(("8", 0.6)),
    "d": _routing(("3B", 0.7), ("4A", 0.5)),   # 4A acceptable: ignored
    "e": _routing(("1A", 0.6), ("1D", 0.4)),   # wrong primary, nothing missing
    "f": None,                                  # router error
}


def test_metrics_match_hand_computed_values() -> None:
    result = score(FLAGS, ROUTINGS, "fake", {"f": "boom"})

    assert result.n == 6
    assert result.primary_accuracy == pytest.approx(4 / 6)
    assert result.missed_rate == pytest.approx(2 / 6)
    # 6 statements x 17 tags, minus the one acceptable pair; squared errors sum to 3.11.
    assert result.brier == pytest.approx(3.11 / (6 * len(TAGS) - 1))
    assert result.confusion == {
        "1A": TagCounts(tp=1, fp=2), "1D": TagCounts(tp=1), "2A": TagCounts(tp=1), "3B": TagCounts(tp=1),
        "5A": TagCounts(fn=1), "7": TagCounts(fn=1), "8": TagCounts(tp=1),
    }
    assert result.misses == {"b": ("2A", "2A", ["5A"]), "e": ("1D", "1A", []), "f": ("7", None, ["7"])}
    assert not result.meets_targets


def test_reliability_bins_include_empty_ones() -> None:
    bins = score(FLAGS, ROUTINGS).reliability

    assert len(bins) == 10
    by_low = {round(b.low, 1): b for b in bins}
    for empty in (0.0, 0.1, 0.2, 0.5):
        assert by_low[empty].count == 0 and by_low[empty].mean_p is None and by_low[empty].observed is None
    assert (by_low[0.3].count, by_low[0.3].observed) == (1, 0.0)
    assert (by_low[0.4].count, by_low[0.4].observed) == (1, 1.0)
    assert (by_low[0.6].count, by_low[0.6].mean_p, by_low[0.6].observed) == (2, pytest.approx(0.6), 0.5)
    assert all(by_low[x].observed == 1.0 for x in (0.7, 0.8, 0.9))


def test_probability_one_falls_in_last_bin() -> None:
    bins = score([_flag("a", "1A")], {"a": _routing(("1A", 1.0))}).reliability
    assert bins[-1].count == 1 and bins[-1].high == 1.0


def test_missed_tag_counted_once_per_statement() -> None:
    flag = _flag("x", "2A", {"2A", "5A", "4A"})
    result = score([flag], {"x": _routing(("2A", 0.9))})

    assert result.missed_rate == 1.0
    assert result.misses["x"] == ("2A", "2A", ["4A", "5A"])
    assert result.confusion["5A"].fn == 1 and result.confusion["4A"].fn == 1


def test_perfect_router_meets_targets() -> None:
    routings = {f.id: _routing(*[(f.primary, 0.9)] + [(t, 0.8) for t in sorted(f.required - {f.primary})])
                for f in FLAGS}
    result = score(FLAGS, routings)
    assert result.primary_accuracy == 1.0 and result.missed_rate == 0.0 and result.meets_targets


def test_empty_set_is_an_error() -> None:
    with pytest.raises(EvaluationError):
        score([], {})


@dataclass
class _Router:
    label: str = "scripted"

    def route(self, statement, document, workspace):
        if statement.id == "f":
            raise RoutingError("bad answer")
        return ROUTINGS[statement.id]


def test_run_records_router_errors_as_misses(tmp_path: Path) -> None:
    result = run(FLAGS, _Router(), tmp_path)

    assert result.backend == "scripted"
    assert result.errors == {"f": "RoutingError: bad answer"}
    assert result.primary_accuracy == pytest.approx(4 / 6)


def test_report_is_side_by_side_and_warns_on_unconfirmed_labels() -> None:
    a = score(FLAGS, ROUTINGS, "model:x")
    b = score(FLAGS, ROUTINGS, "other:y")
    text = report([a, b], LabelledSet(FLAGS, "draft"), "2026-11-12")

    assert "not a baseline" in text
    assert "| model:x | 66.7% | 33.3% |" in text and "| other:y |" in text
    assert "| 0.0–0.1 | 0 | - | - |" in text
    assert "not a baseline" not in report([a], LabelledSet(FLAGS, "confirmed"), "2026-11-12")


@pytest.mark.parametrize("raw, problem", [
    ({"flags": [{"id": "a", "text": "t", "primary": "1A", "required": ["2A"]}]}, "include the primary"),
    ({"flags": [{"id": "a", "text": "t", "primary": "9Z", "required": ["9Z"]}]}, "unknown tag"),
    ({"flags": [{"id": "a", "text": "t", "primary": "1A", "required": ["1A"], "acceptable": ["1A"]}]}, "both"),
    ({"flags": [{"id": "a", "text": "t", "primary": "1A", "required": ["1A"]}] * 2}, "repeated"),
    ({"flags": [{"id": "a", "text": "", "primary": "1A", "required": ["1A"]}]}, "text"),
    ({"nope": []}, "flags"),
])
def test_loader_rejects_bad_labels(tmp_path: Path, raw, problem) -> None:
    import yaml

    path = tmp_path / "set.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(EvaluationError, match=problem):
        load_labelled(path)


def test_shipped_labelled_set_is_valid() -> None:
    labelled = load_labelled(LABELLED_SET)

    assert 45 <= len(labelled.flags) <= 60
    assert labelled.status in ("draft", "confirmed")
    assert all(f.citation and f.document for f in labelled.flags)
    covered = {f.primary for f in labelled.flags}
    assert covered >= {"1A", "1B", "1C", "1D", "2A", "2B", "2C", "3A", "3B", "3C", "4A", "4B", "5A", "5B",
                       "6", "7", "8"}


def test_eval_routing_cli_writes_report_offline(tmp_path: Path, monkeypatch, capsys) -> None:
    import yaml

    from redflag_sim import cli

    labelled = tmp_path / "set.yaml"
    labelled.write_text(yaml.safe_dump({"status": "draft", "flags": [
        {"id": f.id, "text": f.text, "citation": f.citation, "document": f.document, "primary": f.primary,
         "required": sorted(f.required), "acceptable": sorted(f.acceptable)} for f in FLAGS]}), encoding="utf-8")
    monkeypatch.setattr(cli, "_routers", lambda choice, backend: [_Router()])

    assert cli.main(["eval-routing", "--set", str(labelled), "--out", str(tmp_path / "eval")]) == 0

    reports = list((tmp_path / "eval").glob("routing-*.md"))
    assert len(reports) == 1 and "| scripted | 66.7% |" in reports[0].read_text(encoding="utf-8")
    captured = capsys.readouterr()
    assert "not confirmed" in captured.err and "scripted: primary 66.7%" in captured.out
