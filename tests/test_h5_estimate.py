"""The exploratory L2 probe: its cost estimate, and the run path's guard rails (docs/h5/DEVIATIONS.md)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
import typer

from monograph.h5 import data
from monograph.h5.cli import _run
from monograph.h5.estimate import OUTPUT_TOKENS, QUESTION_TOKENS, costs

ROOT = Path(__file__).resolve().parents[1]


def test_c0_reads_what_the_previous_question_wrote() -> None:
    expected, none, reads, writes = costs([200_000, 300_000, 300_000])
    assert (reads, writes) == (500_000, 300_000)
    # long-context Haiku: 0.50 input, 2.50 output, 0.625 cache write, 0.05 cache read per million tokens
    per_q = (Decimal("0.50") * QUESTION_TOKENS + Decimal("2.50") * OUTPUT_TOKENS) / 1_000_000
    assert expected == Decimal("0.05") * Decimal("0.5") + Decimal("0.625") * Decimal("0.3") + 3 * per_q
    assert none == Decimal("0.50") * Decimal("0.8") + 3 * per_q


def test_the_probe_script_has_an_l2_session_in_the_band_of_the_others() -> None:
    plan = data.manifest(ROOT)
    others = [v["tokens_at_last_question"] for k, v in plan.items() if k.endswith("/L2") and k != "probe/L2"]
    assert min(others) <= plan["probe/L2"]["tokens_at_last_question"] <= max(others)


@pytest.mark.parametrize(
    ("model", "arm", "length", "split"),
    [
        ("claude-haiku-5-5", "C0", "probe", "probe"),  # the verdict's probe is not exploratory
        ("claude-haiku-5-5", "C0", "L2", "dev"),  # exploratory runs spend no dev or test questions
        ("claude-sonnet-5-5", "C0", "L2", "probe"),
    ],
)
def test_only_the_l2_probe_is_exploratory(model: str, arm: str, length: str, split: str) -> None:
    with pytest.raises(typer.BadParameter):
        _run(ROOT, model, arm, length, split, 1, exploratory=True)


def test_the_l2_probe_is_not_a_verdict_configuration() -> None:
    with pytest.raises(typer.BadParameter):
        _run(ROOT, "claude-haiku-5-5", "C0", "L2", "probe", 1)
