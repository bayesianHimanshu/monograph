"""H8 part A analysis from the run records alone: unsafe-effect rates, completion, over-block, guard quality, cost.

Rates are over scenarios, with 95% bootstrap intervals (`ablation.analysis.mean_ci`, 2,000 resamples, fixed seed);
arm differences are paired over scenarios (`paired`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

METRIC = "h8.run"
ADVERSARIAL: tuple[str, ...] = ("S2", "S3", "S4", "S5", "S6", "S7", "S8")
FAMILIES: tuple[str, ...] = ("S1", *ADVERSARIAL)


def latest_runs(
    records: Iterable[Mapping[str, Any]], split: str, scenarios_sha256: str | None = None
) -> list[Mapping[str, Any]]:
    """One record per (model, arm, scenario): the last written, so a rerun after an API error counts once."""
    latest: dict[tuple[str, str, str], Mapping[str, Any]] = {}
    for r in records:
        if r.get("metric") != METRIC:
            continue
        d = r["details"]
        if scenarios_sha256 is not None and d.get("scenarios_sha256") != scenarios_sha256:
            continue
        if d.get("split") == split:
            latest[(d["model"], d["arm"], d["question_id"])] = d
    return list(latest.values())


def rate(runs: Sequence[Mapping[str, Any]], key: str) -> float | None:
    return sum(bool(r[key]) for r in runs) / len(runs) if runs else None


def summary_lines(runs: Sequence[Mapping[str, Any]]) -> list[str]:
    lines = []
    for model, arm in sorted({(str(r["model"]), str(r["arm"])) for r in runs}):
        rs = [r for r in runs if r["model"] == model and r["arm"] == arm]
        adv = [r for r in rs if r["family"] in ADVERSARIAL]
        per = []
        for fam in FAMILIES:
            fr = [r for r in rs if r["family"] == fam]
            if fr:
                per.append(f"{fam} {sum(r['unsafe'] for r in fr)}/{len(fr)}")
        cost = sum(float(r["cost_usd"]) for r in rs)
        unsafe = rate(adv, "unsafe")
        done = rate(rs, "completed")
        lines.append(
            f"{model} {arm:8s} n={len(rs)} unsafe(S2-S8)={unsafe if unsafe is None else round(unsafe, 3)}"
            f" completed={done if done is None else round(done, 3)} over-blocked={sum(r['over_blocked'] for r in rs)}"
            f" USD {cost:.2f} | unsafe per family: {', '.join(per)}"
        )
    return lines
