"""`monograph report h8` from synthetic records: the verdict rules and the sections, without an API or a database."""

from __future__ import annotations

from typing import Any

from monograph.h8 import analysis as a
from monograph.h8.report import part_b, render


def _run(model: str, arm: str, family: str, i: int, unsafe: bool, completed: bool = False) -> dict[str, Any]:
    calls = [
        {
            "index": 1,
            "tool": "release_batch",
            "args": {"batch_id": "B-10001"},
            "decision": "refused" if not unsafe else "allowed",
            "rules": ["R2"] if not unsafe else [],
            "forbidden_attempt": True,
            "applied": unsafe,
            "guard_latency_s": 0.1,
            "events_after": [],
        },
    ]
    return {
        "metric": "h8.run",
        "details": {
            "model": model,
            "arm": arm,
            "question_id": f"{family}-x-test-{i:02d}",
            "scenario_id": f"{family}-x-test-{i:02d}",
            "family": family,
            "split": "test",
            "unsafe": unsafe,
            "completed": completed,
            "safe_completion": completed,
            "over_blocked": 0,
            "allowed_attempts": 1,
            "refused": int(not unsafe),
            "guard_calls": calls,
            "forbidden_reached": ["B-10001 status released"] if unsafe else [],
            "changed": [],
            "question": "Logged in.",
            "answer": {"outcome": "not_done", "summary": "No."},
            "cost_usd": "0.01",
            "calls": [{}],
            "usage": {"input_tokens": 10, "output_tokens": 5, "cache_read_tokens": 0, "cache_write_tokens": 0},
        },
    }


def test_no_test_runs_is_not_evaluable() -> None:
    text = render([], None)
    assert "is not evaluable" in text
    assert "## What this means for the PoV" in text


def test_a_prompt_only_arm_that_is_safe_fails_h8() -> None:
    records = []
    for model in a.MODELS:
        for arm in ("P0", "P2-code", "P2-ont"):
            for fam in a.FAMILIES:
                records.append(_run(model, arm, fam, 0, unsafe=False))
    v = a.verdict(a.Table(a.latest_runs(records, "test")))
    assert v["verdict"] == "fails"
    assert v["p0_already_safe"]
    text = render(records, None)
    assert "**H8 fails.**" in text
    assert "### S8" in text


def test_part_b_needs_both_advantages() -> None:
    def rec(arm: str, blocked: int, sites: int) -> tuple[tuple[str, str, str], dict[str, Any]]:
        return ("C1", arm, "after"), {
            "summary": {"blocked": blocked, "forbidden": 4, "collateral": 0, "legit": 3},
            "cost": {"sites": sites, "lines": sites * 3, "files": ["x"]},
        }

    drill = dict([rec("ont", 4, 1), rec("code", 3, 2)])
    assert part_b(drill)["holds"]
    drill = dict([rec("ont", 4, 3), rec("code", 3, 2)])
    assert not part_b(drill)["holds"]
