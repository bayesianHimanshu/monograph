"""H5.1's numbers from the results JSONL alone: accuracy with 95% bootstrap intervals (questions resampled, 10,000
draws, fixed seed), paired differences between arms on the same questions, stale and retracted rates, and the
score lines `monograph h5_1 score` prints."""

from __future__ import annotations

import random
import statistics
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from monograph.h5_1 import cost

DRAWS = 10_000
SEED = 20261129
TYPES: tuple[str, ...] = ("M1", "M2", "M3", "M4", "M5", "M6")


@dataclass(frozen=True, slots=True)
class Estimate:
    value: float
    low: float
    high: float
    n: int


def runs(records: Iterable[Mapping[str, Any]], split: str) -> dict[cost.Key, list[Mapping[str, Any]]]:
    """The question records of the latest run of each configuration, by (model, arm, length, split)."""
    out: dict[cost.Key, list[Mapping[str, Any]]] = defaultdict(list)
    for r in cost.latest_runs(records, split):
        if r["metric"] == f"{cost.METRIC}.run":
            out[cost.key(r["details"])].append(r["details"])
    return out


def accuracy(rows: Sequence[Mapping[str, Any]], seed: int = SEED) -> Estimate | None:
    if not rows:
        return None
    hits = [1.0 if r["correct"] else 0.0 for r in rows]
    rng = random.Random(seed)
    n = len(hits)
    draws = sorted(sum(hits[rng.randrange(n)] for _ in range(n)) / n for _ in range(DRAWS))
    return Estimate(sum(hits) / n, draws[int(0.025 * DRAWS)], draws[int(0.975 * DRAWS) - 1], n)


def paired_difference(
    a: Sequence[Mapping[str, Any]], b: Sequence[Mapping[str, Any]], seed: int = SEED
) -> Estimate | None:
    """a minus b on the questions both answered, resampling questions."""
    by_a = {r["question_id"]: 1.0 if r["correct"] else 0.0 for r in a}
    by_b = {r["question_id"]: 1.0 if r["correct"] else 0.0 for r in b}
    ids = sorted(set(by_a) & set(by_b))
    if not ids:
        return None
    diffs = [by_a[i] - by_b[i] for i in ids]
    rng = random.Random(seed)
    n = len(diffs)
    draws = sorted(sum(diffs[rng.randrange(n)] for _ in range(n)) / n for _ in range(DRAWS))
    return Estimate(sum(diffs) / n, draws[int(0.025 * DRAWS)], draws[int(0.975 * DRAWS) - 1], n)


def only_types(rows: Sequence[Mapping[str, Any]], types: Iterable[str]) -> list[Mapping[str, Any]]:
    keep = set(types)
    return [r for r in rows if r["type"] in keep]


def stale_retracted_rate(rows: Sequence[Mapping[str, Any]]) -> float | None:
    if not rows:
        return None
    return sum(r.get("outcome") in ("stale", "retracted") for r in rows) / len(rows)


def latency(rows: Sequence[Mapping[str, Any]]) -> tuple[float | None, float | None]:
    values = [float(r["latency_s"]) for r in rows if r.get("latency_s") is not None]
    return (statistics.median(values) if values else None, cost.percentile(values, 0.95))


def score_lines(records: Iterable[Mapping[str, Any]], split: str) -> list[str]:
    records = list(records)
    by_config = runs(records, split)
    per_session = cost.sessions(cost.latest_runs(records, split))
    lines = []
    for k in sorted(by_config):
        rows = by_config[k]
        acc = accuracy(rows)
        types = " ".join(
            f"{t} {sum(r['correct'] for r in only_types(rows, [t]))}/{len(only_types(rows, [t]))}" for t in TYPES
        )
        c = cost.arm_cost(per_session[k])
        p50, p95 = latency(rows)
        per_correct = f"{c.per_correct:.4f}" if c.per_correct is not None else "-"
        assert acc is not None
        lines.append(
            f"{k[0]} {k[1]} {k[2]}: accuracy {acc.value:.3f} [{acc.low:.3f}, {acc.high:.3f}] ({types}); "
            f"USD {c.total:.2f} (ingestion {c.ingestion:.2f}), per correct {per_correct}; "
            f"p50 {p50 or 0:.1f} s, p95 {p95 or 0:.1f} s"
        )
    return lines or [f"no {split} results in results/h5_1"]
