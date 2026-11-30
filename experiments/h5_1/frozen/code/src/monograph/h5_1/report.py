"""`monograph report h5_1`: docs/h5_1/RESULTS.md from results/h5_1 alone (docs/h5_1/PREREG.md fixes what it tests).

The verdicts are computed on the test split, Haiku; Sonnet is reported beside them and does not enter the verdict.
The ceiling marks (types on which C0 scored 0.97 or more at L2 on dev) are recomputed from the dev lines, so the
report needs no other input; the PREREG states the same marks.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from monograph.h5_1 import analysis, cost

HAIKU, SONNET = "claude-haiku-5-5", "claude-sonnet-5-5"
ARMS: tuple[str, ...] = ("C0", "C1", "C3", "C3-oracle")
CEILING = 0.97
P1_RATIO = Decimal("0.25")
P2_POINT, P2_LOW, FAIL_GAP = -0.03, -0.06, -0.05
P3_C0_DROP, P3_C3_DROP = 0.03, 0.01
P4_GAP = 0.05
EXAMPLE_TURNS = 6  # the first and last three when more turns told it
TOKENS_AT = {"L1": "about 150K", "L2": "about 790K"}

Verdict = tuple[bool | None, str]
Rows = Sequence[Mapping[str, Any]]


def _row(*cells: object) -> str:
    return "| " + " | ".join(str(c) for c in cells) + " |"


def _head(*names: str) -> list[str]:
    return [_row(*names), "|" + "---|" * len(names)]


def _f(x: float | Decimal | None, digits: int = 3) -> str:
    return "-" if x is None else f"{x:.{digits}f}"


def ceiling_marks(records: Rows) -> list[str]:
    dev = analysis.runs(records, "dev").get((HAIKU, "C0", "L2", "dev"), [])
    out = []
    for t in analysis.TYPES:
        rows = analysis.only_types(dev, [t])
        if rows and sum(bool(r["correct"]) for r in rows) / len(rows) >= CEILING:
            out.append(t)
    return out


@dataclass(frozen=True, slots=True)
class Verdicts:
    p1: Verdict
    p2: Verdict
    p3: Verdict
    p4: Verdict
    p5: Verdict
    overall: str


def _p1(per: Mapping[cost.Key, Mapping[str, cost.SessionCost]]) -> Verdict:
    a, b = per.get((HAIKU, "C0", "L2", "test")), per.get((HAIKU, "C3", "L2", "test"))
    if not a or not b:
        return (None, "not measured")
    c0, c3 = cost.arm_cost(a), cost.arm_cost(b)
    if not c0.per_correct or c3.per_correct is None:
        return (None, "not measured")
    ratio = c3.per_correct / c0.per_correct
    text = (
        f"C3 USD {c3.per_correct:.4f} per correct answer against C0's USD {c0.per_correct:.4f}:"
        f" ratio {ratio:.3f} (needs at most 0.25)"
    )
    return (ratio <= P1_RATIO, text)


def verdicts(records: Rows) -> Verdicts:
    runs = analysis.runs(records, "test")
    per = cost.sessions(cost.latest_runs(records, "test"))
    informative = [t for t in analysis.TYPES if t not in ceiling_marks(records)]

    def rows(arm: str, length: str, types: Sequence[str] = analysis.TYPES) -> list[Mapping[str, Any]]:
        return analysis.only_types(runs.get((HAIKU, arm, length, "test"), []), types)

    def acc(arm: str, length: str, types: Sequence[str]) -> float | None:
        e = analysis.accuracy(rows(arm, length, types))
        return e.value if e else None

    p1 = _p1(per)
    diff = analysis.paired_difference(rows("C3", "L2", informative), rows("C0", "L2", informative))
    p2: Verdict = (None, "not measured")
    if diff:
        p2 = (
            diff.value >= P2_POINT and diff.low >= P2_LOW,
            f"C3 minus C0 {diff.value:+.3f}, paired 95% interval [{diff.low:+.3f}, {diff.high:+.3f}] on {diff.n}"
            f" questions of the informative types (needs at least -0.03, lower bound at least -0.06)",
        )
    p3: Verdict = (None, "not measured")
    a = [acc("C0", "L1", informative), acc("C0", "L2", informative)]
    a += [acc("C3", "L1", informative), acc("C3", "L2", informative)]
    if a[0] is not None and a[1] is not None and a[2] is not None and a[3] is not None:
        c0_drop, c3_drop = a[0] - a[1], a[2] - a[3]
        p3 = (
            c0_drop >= P3_C0_DROP and c3_drop <= P3_C3_DROP,
            f"from L1 to L2, C0 falls by {c0_drop:.3f} (needs at least 0.03); C3 falls by {c3_drop:.3f}"
            f" (needs at most 0.01); informative types; a negative fall is a rise",
        )
    p4: Verdict = (None, "not measured")
    o, x = acc("C3-oracle", "L2", analysis.TYPES), acc("C3", "L2", analysis.TYPES)
    if o is not None and x is not None:
        gap = o - x
        said = "extraction, not structure, is the bottleneck" if gap >= P4_GAP else "extraction is not shown to be"
        p4 = (gap >= P4_GAP, f"C3-oracle minus C3 at L2 {gap:+.3f} (0.05 or more says the bottleneck): {said}")
    p5: Verdict = (None, "not measured")
    rates = {arm: analysis.stale_retracted_rate(rows(arm, "L2")) for arm in ARMS}
    measured = {k: v for k, v in rates.items() if v is not None}
    if len(measured) == len(ARMS):
        top = max(measured.values())
        p5 = (
            measured["C1"] == top and sum(v == top for v in measured.values()) == 1,
            "stale plus retracted at L2: " + ", ".join(f"{k} {v:.3f}" for k, v in measured.items()),
        )
    if p1[0] is None or p2[0] is None or diff is None:
        overall = "Not decided: a configuration the verdict needs has not run"
    elif p1[0] is False or diff.value < FAIL_GAP:
        overall = "H5.1 fails"
    elif p1[0] and p2[0]:
        overall = "H5.1 holds"
    else:
        overall = "H5.1 partly holds"
    return Verdicts(p1, p2, p3, p4, p5, overall)


def _word(v: bool | None) -> str:
    return {True: "holds", False: "does not hold", None: "not measured"}[v]


def render(records: Rows) -> str:
    v = verdicts(records)
    marks = ceiling_marks(records)
    runs = analysis.runs(records, "test")
    per = cost.sessions(cost.latest_runs(records, "test"))
    out = [
        "# H5.1 results",
        "",
        "Generated by `monograph report h5_1` from results/h5_1 alone; do not edit by hand. The predictions and the",
        "verdict rule are fixed in docs/h5_1/PREREG.md. Verdicts use the test split and Haiku (`claude-haiku-5-5`);",
        "Sonnet (`claude-sonnet-5-5`) is reported with the same measures and does not enter them.",
        "",
        "## Verdicts",
        "",
        f"**{v.overall}.**",
        "",
        *_head("Prediction", "Verdict", "Numbers"),
    ]
    names = ("P1 cost", "P2 accuracy", "P3 crossover", "P4 bottleneck", "P5 stale and retracted")
    for name, (ok, text) in zip(names, (v.p1, v.p2, v.p3, v.p4, v.p5), strict=True):
        out.append(_row(name, _word(ok), text))
    out += [
        "",
        "Types marked non-informative for accuracy by the ceiling rule (C0 at L2 on dev, 0.97 or more):"
        f" {', '.join(marks) or 'none'}. P2 and P3 use the other types; P1, P4 and P5 use all types.",
        "",
    ]
    out += accuracy_section(runs)
    out += cost_section(per)
    out += crossover_section(runs, per)
    out += stale_section(runs)
    out += extraction_section(records, runs)
    out += latency_section(runs)
    out += examples_section(records, runs)
    out += pov_section(records, v)
    return "\n".join(out) + "\n"


def accuracy_section(runs: Mapping[cost.Key, Rows]) -> list[str]:
    out = ["## Accuracy per type", "", *_head("Model", "Arm", "Length", *analysis.TYPES, "All (95% interval)")]
    for k in sorted(runs):
        rows = runs[k]
        cells = []
        for t in analysis.TYPES:
            r = analysis.only_types(rows, [t])
            cells.append(f"{sum(bool(x['correct']) for x in r)}/{len(r)}" if r else "-")
        e = analysis.accuracy(rows)
        shown = f"{e.value:.3f} [{e.low:.3f}, {e.high:.3f}]" if e else "-"
        out.append(_row(k[0], k[1], k[2], *cells, shown))
    return [*out, ""]


def _pairs(per: Mapping[cost.Key, Mapping[str, cost.SessionCost]]) -> list[tuple[str, str, Any, Any]]:
    out = []
    for model in (HAIKU, SONNET):
        for length in ("L1", "L2"):
            a, b = per.get((model, "C0", length, "test")), per.get((model, "C3", length, "test"))
            if a and b:
                out.append((model, length, a, b))
    return out


def cost_section(per: Mapping[cost.Key, Mapping[str, cost.SessionCost]]) -> list[str]:
    out = [
        "## Cost",
        "",
        "Every call is priced on its own usage at the real rates (cache writes and reads, and the long-context",
        "rate above 100K prompt tokens); ingestion (C3's extraction of every turn, C1's summaries) is charged to its",
        "session.",
        "",
        *_head(
            "Model", "Arm", "Length", "Sessions", "Ingestion USD", "Questions USD", "USD per session",
            "USD per question", "USD per correct", "Input", "Output", "Cache read", "Cache write",
        ),
    ]  # fmt: skip
    for k in sorted(per):
        c = cost.arm_cost(per[k])
        tk = c.tokens
        out.append(
            _row(
                k[0], k[1], k[2], c.sessions, f"{c.ingestion:.2f}", f"{c.question_cost:.2f}", f"{c.per_session:.3f}",
                f"{c.per_question:.4f}", _f(c.per_correct, 4), f"{tk['input_tokens']:,}", f"{tk['output_tokens']:,}",
                f"{tk['cache_read_tokens']:,}", f"{tk['cache_write_tokens']:,}",
            )
        )  # fmt: skip
    out += [
        "",
        "Sensitivities, outside the verdict: **C3 update-only** counts its ingestion over update turns only (what C3",
        "would cost if a free, perfect filter chose the turns to read); **C0 with no cache hits** reprices its cache",
        "reads and writes as plain input (questions hours apart miss the 5-minute cache).",
        "",
        *_head("Model", "Length", "C0 per correct", "C0, no cache hits", "C3 per correct", "C3 update-only"),
    ]
    for model, length, a, b in _pairs(per):
        ca, cb = cost.arm_cost(a), cost.arm_cost(b)
        out.append(
            _row(
                model, length, _f(ca.per_correct, 4), _f(ca.per_correct_no_cache, 4), _f(cb.per_correct, 4),
                _f(cb.per_correct_update_only, 4),
            )
        )  # fmt: skip
    out += [
        "",
        "### Break-even",
        "",
        "Questions per session past which C3's total cost (ingestion plus questions) is below C0's, per session:",
        "n* = C3's ingestion / (C0's cost per question - C3's). A session where C3's questions cost as much as C0's",
        "never breaks even.",
        "",
        *_head("Model", "Length", "Median n*", "Range", "Sessions", "Never", "Update-only median n*"),
    ]
    for model, length, a, b in _pairs(per):
        be, bu = cost.break_even_summary(b, a), cost.break_even_summary(b, a, update_only=True)
        span = f"{_f(be.low, 1)} to {_f(be.high, 1)}"
        out.append(_row(model, length, _f(be.median, 1), span, be.sessions, be.never, _f(bu.median, 1)))
    return [*out, ""]


def crossover_section(
    runs: Mapping[cost.Key, Rows], per: Mapping[cost.Key, Mapping[str, cost.SessionCost]]
) -> list[str]:
    out = [
        "## The crossover: L1 to L2",
        "",
        *_head("Model", "Arm", "L1 accuracy", "L2 accuracy", "Change", "L1 USD per question", "L2 USD per question"),
    ]
    for arm in ARMS:
        a1 = analysis.accuracy(runs.get((HAIKU, arm, "L1", "test"), []))
        a2 = analysis.accuracy(runs.get((HAIKU, arm, "L2", "test"), []))
        c1, c2 = per.get((HAIKU, arm, "L1", "test")), per.get((HAIKU, arm, "L2", "test"))
        if a1 and a2:
            q1 = cost.arm_cost(c1).total / a1.n if c1 else None
            q2 = cost.arm_cost(c2).total / a2.n if c2 else None
            change = f"{a2.value - a1.value:+.3f}"
            out.append(_row(HAIKU, arm, f"{a1.value:.3f}", f"{a2.value:.3f}", change, _f(q1, 4), _f(q2, 4)))
    return [*out, "", "USD per question here includes the arm's ingestion, spread over its questions.", ""]


def stale_section(runs: Mapping[cost.Key, Rows]) -> list[str]:
    out = [
        "## Stale answers and retracted facts",
        "",
        "Share of each configuration's questions answered with a superseded value (stale) or a retracted one.",
        "",
        *_head("Model", "Arm", "Length", "Stale", "Retracted", "Stale + retracted"),
    ]
    for k in sorted(runs):
        rows = runs[k]
        n = len(rows)
        st = sum(r.get("outcome") == "stale" for r in rows) / n
        rt = sum(r.get("outcome") == "retracted" for r in rows) / n
        out.append(_row(k[0], k[1], k[2], f"{st:.3f}", f"{rt:.3f}", f"{st + rt:.3f}"))
    return [*out, ""]


def extraction_section(records: Rows, runs: Mapping[cost.Key, Rows]) -> list[str]:
    lines = [r for r in records if r.get("metric") == f"{cost.METRIC}.extraction"]
    lines = [r for r in lines if r["details"].get("split") == "test"]
    out = ["## C3 against C3-oracle: extraction", ""]
    gaps = []
    for model in (HAIKU, SONNET):
        for length in ("L1", "L2"):
            o = analysis.accuracy(runs.get((model, "C3-oracle", length, "test"), []))
            x = analysis.accuracy(runs.get((model, "C3", length, "test"), []))
            if o and x:
                gaps.append(_row(model, length, f"{o.value:.3f}", f"{x.value:.3f}", f"{o.value - x.value:+.3f}"))
    if gaps:
        out += [*_head("Model", "Length", "C3-oracle", "C3", "Gap"), *gaps, ""]
    if not lines:
        return [*out, "No extraction scores yet (`monograph h5_1 score --split test`).", ""]
    last: dict[tuple[str, str, str], Mapping[str, Any]] = {}
    for r in lines:
        d = r["details"]
        last[(d["model"], d["length"], d["script"])] = d
    groups: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for (m, length, _), d in last.items():
        groups.setdefault((m, length), []).append(d)
    out += [
        "Assertions written to the log against the stream's events, matched per turn on entity, attribute,",
        "canonical value, valid-from date and kind.",
        "",
        *_head(
            "Model", "Length", "Precision", "Recall", "Gold events", "Pydantic rounds", "SHACL rounds", "Dropped",
            "Invalid turns", "Turns read",
        ),
    ]  # fmt: skip
    for (m, length), ds in sorted(groups.items()):
        tp, fp = sum(d["true_positives"] for d in ds), sum(d["false_positives"] for d in ds)
        g = sum(d["gold_events"] for d in ds)

        def total(field: str, ds: list[Mapping[str, Any]] = ds) -> int:
            return sum(int(d[field]) for d in ds)

        out.append(
            _row(
                m, length, _f(tp / (tp + fp) if tp + fp else None), _f(tp / g if g else None), g,
                total("pydantic_rounds"), total("shacl_rounds"), total("dropped"), total("invalid_turns"),
                f"{total('turns'):,}",
            )
        )  # fmt: skip
    return [*out, ""]


def latency_section(runs: Mapping[cost.Key, Rows]) -> list[str]:
    out = ["## Latency per question", "", *_head("Model", "Arm", "Length", "p50 s", "p95 s")]
    for k in sorted(runs):
        p50, p95 = analysis.latency(runs[k])
        out.append(_row(k[0], k[1], k[2], _f(p50, 1), _f(p95, 1)))
    note = "Ingestion latency (C3's extraction, C1's folds) is paid as turns arrive and is not in these figures."
    return [*out, "", note, ""]


def _shown(answer: Mapping[str, Any] | None) -> str:
    a = answer or {}
    for k in ("value", "values", "decision"):
        if a.get(k):
            return str(a[k])
    if a.get("source") or a.get("learned_on"):
        return f"{a.get('source')}, {a.get('learned_on')}"
    return "-"


def examples_section(records: Rows, runs: Mapping[cost.Key, Rows]) -> list[str]:
    ex = [r["details"] for r in records if r.get("metric") == f"{cost.METRIC}.example"]
    ex = [d for d in ex if d.get("split") == "test"]
    out = [
        "## Worked examples",
        "",
        "Two questions per core type, the first two of each type in question-ID order (fixed before any result).",
        "",
    ]
    if not ex:
        return [*out, "No examples yet (`monograph h5_1 score --split test`).", ""]
    seen: dict[str, Mapping[str, Any]] = {str(d["question_id"]): d for d in ex}
    for qid, d in sorted(seen.items(), key=lambda kv: (str(kv[1]["type"]), kv[0])):
        out += [f"### {qid} ({d['type']})", "", f"**Question.** {d['question']}", "", f"**Gold.** `{d['gold']}`", ""]
        turns = d["turns"]
        if len(turns) > EXAMPLE_TURNS:
            turns = turns[: EXAMPLE_TURNS // 2] + turns[-(EXAMPLE_TURNS - EXAMPLE_TURNS // 2) :]
        if turns:
            shown = "The turns" if len(turns) == len(d["turns"]) else f"{len(turns)} of the {len(d['turns'])} turns"
            out += [f"{shown} that told this attribute before the question:", ""]
            for t in turns:
                out += ["```text", str(t["text"]).strip(), "```", ""]
        out += _head("Model", "Arm", "Length", "Answer", "Outcome")
        for k in sorted(runs):
            for r in runs[k]:
                if str(r["question_id"]) == qid:
                    out.append(_row(k[0], k[1], k[2], f"`{_shown(r.get('answer'))}`", r.get("outcome")))
        out.append("")
    return out


def pov_section(records: Rows, v: Verdicts) -> list[str]:
    per = cost.sessions(cost.latest_runs(records, "test"))
    runs = analysis.runs(records, "test")
    out = ["## What this means for the PoV", ""]
    facts = []
    for model, length, a, b in _pairs(per):
        if model != HAIKU:
            continue
        ca, cb = cost.arm_cost(a), cost.arm_cost(b)
        be = cost.break_even_summary(b, a)
        ratio = cb.per_correct / ca.per_correct if cb.per_correct is not None and ca.per_correct else None
        facts.append(
            f"at {length} ({TOKENS_AT[length]} tokens of history), C3 costs {_f(ratio, 2)} of C0 per correct answer"
            f" and pays for its ingestion after a median of {_f(be.median, 1)} questions per session"
            f" ({be.never} of {be.sessions} sessions never)"
        )
    lead = f"**{v.overall}.**"
    out.append(f"{lead} On Haiku, " + "; ".join(facts) + "." if facts else lead)
    out.append("")
    o = analysis.accuracy(runs.get((HAIKU, "C3-oracle", "L2", "test"), []))
    x = analysis.accuracy(runs.get((HAIKU, "C3", "L2", "test"), []))
    c0 = analysis.accuracy(runs.get((HAIKU, "C0", "L2", "test"), []))
    if o and x and c0:
        out.append(
            f"At L2 the same log populated from the gold stream scores {o.value:.3f} against C3's {x.value:.3f} and"
            f" C0's {c0.value:.3f}. C3-oracle minus C3 ({o.value - x.value:+.3f}) is what extraction loses;"
            f" C3-oracle minus C0 ({o.value - c0.value:+.3f}) is what the structure itself adds over full history."
            " The cost of a fact store is its ingestion, paid on every turn whether or not a"
            " question ever comes; the break-even above is how many questions a session must carry before that pays."
        )
        out.append("")
    return out
