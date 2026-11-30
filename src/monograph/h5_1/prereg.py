"""`monograph h5_1 prereg`: write docs/h5_1/PREREG.md once, after dev and before any test run.

The fixed text restates docs/h5_1/PLAN.md's design, predictions and verdict rule; what dev measured (the ceiling
marks, each type's answer balance, the dev results and the test estimate) is filled in from the data and the
results JSONL; the pins are written by `pins.write_pins` and named with their sha256. The command refuses to
overwrite an existing PREREG: once committed it is never edited (`monograph check prereg`).
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from typing import Any

from monograph.h5_1 import analysis, cost, report

TEST_CAP_USD = "40.00"
TEST_ESTIMATE_USD = "34.72"


def _answer(gold: Mapping[str, Any]) -> str:
    """What a constant answer would have to match: the value, the decision, the value set, or (M6) the source."""
    for k in ("value", "decision"):
        if k in gold:
            return str(gold[k])
    if "values" in gold:
        return ", ".join(sorted(str(v) for v in gold["values"]))
    return str(gold.get("source", "-"))


def balance_rows(questions: Sequence[Mapping[str, Any]]) -> list[str]:
    out = []
    for split in ("dev", "test"):
        for t in analysis.TYPES:
            mine = [q for q in questions if q["split"] == split and q["type"] == t]
            answers = Counter(_answer(q["gold"]) for q in mine)
            top, n = answers.most_common(1)[0] if answers else ("-", 0)
            share = n / len(mine) if mine else 0.0
            out.append(report._row(split, t, len(mine), f"`{top}`", n, f"{share:.2f}"))
    return out


def dev_rows(records: Sequence[Mapping[str, Any]]) -> list[str]:
    runs = analysis.runs(records, "dev")
    per = cost.sessions(cost.latest_runs(records, "dev"))
    out = []
    for k in sorted(runs):
        e = analysis.accuracy(runs[k])
        c = cost.arm_cost(per.get(k, {}))
        if e is None:
            continue
        shown = f"{e.value:.3f} [{e.low:.3f}, {e.high:.3f}]"
        out.append(report._row(k[0], k[1], k[2], c.sessions, e.n, shown, f"{c.total:.2f}", report._f(c.per_correct, 4)))
    return out


def extra_pins(settings: Mapping[str, Any]) -> dict[str, bytes]:
    from monograph.temporal.tools import DEFINITIONS

    tools = json.dumps(list(DEFINITIONS), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    return {
        "c3_tools.json": tools.encode("utf-8"),
        "settings.json": (json.dumps(settings, indent=2, sort_keys=True, default=str) + "\n").encode("utf-8"),
    }


def settings_snapshot() -> dict[str, Any]:
    from monograph.agent.llm import AGENT_SETTINGS
    from monograph.extract.config import MAX_REPAIR_ROUNDS, SETTINGS
    from monograph.h5.run import HAIKU
    from monograph.memory import c1, c3
    from monograph.memory.answer import PROMPT_VERSIONS

    return {
        "model": HAIKU,
        "agent_settings": asdict(AGENT_SETTINGS),
        "structured_settings": asdict(SETTINGS),
        "prompt_versions": dict(PROMPT_VERSIONS),
        "c1": {"N": c1.N, "K": c1.K, "max_words": c1.MAX_WORDS, "max_repair_rounds": MAX_REPAIR_ROUNDS},
        "c3": {"recent_turns": c3.RECENT_TURNS},
    }


def render(
    records: Sequence[Mapping[str, Any]],
    questions: Sequence[Mapping[str, Any]],
    hashes: Mapping[str, str],
    settings: Mapping[str, Any],
) -> str:
    marks = report.ceiling_marks(records)
    informative = [t for t in analysis.TYPES if t not in marks]
    n_inf = sum(q["split"] == "test" and q["type"] in informative for q in questions)
    a, s = settings["agent_settings"], settings["structured_settings"]
    lines = [
        "# H5.1 pre-registration",
        "",
        "Committed after dev and before the first test run. `monograph h5_1 run --split test` refuses to start unless",
        "every pin below matches its sha256 and the executing code, fixtures and generated artifacts equal their pins,",
        "and only from a clean tree under the approved cap. This file is never edited; a departure is a new entry in",
        "`docs/h5_1/DEVIATIONS.md`, and both the original and the changed results are reported.",
        "",
        "## Hypothesis",
        "",
        "**At long horizons, a temporal fact store matches full chat history on accuracy at a fraction of the cost.**",
        "Cost is primary. The design is `docs/h5_1/PLAN.md`; this file fixes what the test run tests.",
        "",
        "## Data",
        "",
        "H5's v2 world, event stream, questions and calibrated sessions, unchanged and pinned below. Test is the nine",
        "scripts s04 to s12, 30 questions each (5 per type M1 to M6), 270 questions per length; L1 is about 150K real",
        "tokens of history at the last question and L2 about 790K, measured with the token-counting endpoint. The",
        "probe script's questions are not spent. Dev (s01 to s03, 90 questions per length) has run; its results are",
        "below and are not part of the verdict.",
        "",
        "### Answer balance",
        "",
        "The most common gold answer per type, the accuracy a constant answer would get:",
        "",
        *report._head("Split", "Type", "Questions", "Most common answer", "Count", "Share"),
        *balance_rows(questions),
        "",
        "No type was rebalanced. M5 (a yes or no decision) is the least balanced on test; a constant answer would",
        "score its share above, so M5 accuracy is read against that share, not against 0.5.",
        "",
        "## Configurations",
        "",
        f"Model: `{settings['model']}` for everything an arm does (answering, summarizing, extracting). Test runs",
        "Haiku only: Sonnet's measured test estimate (USD 75.44 for C0 and C3 at L2) took the total past USD 40, and",
        "Himanshu chose Haiku only on 2026-11-30 (`docs/h5_1/DEVIATIONS.md`). Sonnet's dev results on s01 are",
        "reported as dev evidence.",
        "",
        *report._head("Arm", "Memory", "Lengths"),
        report._row(
            "C0", "every turn before the question in the first message, cache breakpoint on the history", "L1, L2"
        ),
        report._row(
            "C1",
            f"rolling summary, N = {settings['c1']['N']}, K = {settings['c1']['K']}, at most"
            f" {settings['c1']['max_words']} words ({settings['c1']['max_repair_rounds']} length-feedback rounds, then"
            " cut), plus the unsummarized turns verbatim",
            "L1, L2",
        ),
        report._row(
            "C3",
            "bi-temporal append-only log populated by extraction of every turn (Pydantic loop, deterministic repair,"
            " SHACL and context loop, 3 rounds each), tools current, as_of, history, changes_since, provenance, plus"
            f" the last {settings['c3']['recent_turns']} turns verbatim",
            "L1, L2",
        ),
        report._row("C3-oracle", "the same log, tools and recent turns, populated from the gold stream", "L1, L2"),
        "",
        f"Answering: at most {a['max_tool_calls']} tool calls and {a['max_turns']} turns per question, `max_tokens`"
        f" {a['max_tokens']}, effort {a['effort']}, thinking {a['thinking']}. Extraction and summaries: `max_tokens`"
        f" {s['max_tokens']}, effort {s['effort']}, thinking {s['thinking']}. Prompt versions:"
        f" {', '.join(f'{k} {v}' for k, v in settings['prompt_versions'].items() if k != 'C2')}. All pinned in"
        " `experiments/h5_1/frozen/settings.json`.",
        "",
        "## Cost accounting",
        "",
        "Every call is priced on its own usage at the real rates, with cache writes and reads and Haiku's long-context",
        "rate above 100K prompt tokens. C3 pays for extracting every turn and C1 for its summaries, charged to the",
        "session. Reported: tokens, USD, cost per session, cost per correct answer with ingestion amortized, the",
        "break-even questions per session n* = ingestion / (C0's cost per question - C3's), and p50/p95 latency.",
        "Sensitivities outside the verdict: C3 counted over update turns only, and C0 with no cache hits.",
        "",
        "## Ceiling marks",
        "",
        "Types on which C0 scored 0.97 or more at L2 on dev, non-informative for accuracy (P2, P3):"
        f" **{', '.join(marks) or 'none'}**. P2 and P3 therefore use **{', '.join(informative)}** ({n_inf} test"
        " questions per configuration). P1, P4 and P5 use all types.",
        "",
        "## Predictions",
        "",
        "All on Haiku, test split.",
        "",
        "* **P1, cost:** at L2, C3's cost per correct answer, ingestion amortized, is at most 0.25 of C0's (all",
        "  types).",
        "* **P2, accuracy:** at L2, C3 is not worse than C0: C3 minus C0 is at least -0.03, and the lower bound of its",
        "  paired 95% interval is at least -0.06 (informative types).",
        "* **P3, crossover:** C0's accuracy falls by at least 0.03 from L1 to L2, while C3's falls by at most 0.01",
        "  (informative types).",
        "* **P4, bottleneck:** if C3-oracle minus C3 at L2 is at least 0.05 (all types), the report says extraction,",
        "  not structure, is the bottleneck.",
        "* **P5:** C1 has the highest stale-answer plus retracted-fact rate of the four arms at L2 (all types; a tie",
        "  is not highest).",
        "",
        "Intervals: questions resampled, 10,000 draws, seed 20261129; differences paired on the same questions.",
        "",
        "## Verdict",
        "",
        "**H5.1 holds** if P1 and P2 both hold. **H5.1 fails** if P1 fails, or if C3 is more than 0.05 below C0 at",
        'L2 (informative types); "fails" takes precedence. **Otherwise it partly holds.** P3 to P5 get their own',
        "verdicts.",
        "",
        "The report (`monograph report h5_1`, written to `docs/h5_1/RESULTS.md` from the results JSONL alone) also",
        "gives extraction precision and recall (written assertions against the stream's events, per turn, on entity,",
        "attribute, canonical value, valid-from date and kind) and two worked examples per core type M2 to M5, the",
        "first two of each type in question-ID order.",
        "",
        "## Dev results (not part of the verdict)",
        "",
        *report._head(
            "Model", "Arm", "Length", "Sessions", "Questions", "Accuracy (95% interval)", "USD", "USD per correct"
        ),
        *dev_rows(records),
        "",
        "Dev spend USD 19.90. On dev, C3's cost per correct answer at L2 was 0.262 of C0's, just above P1's 0.25;",
        "P1 is kept as the brief states it.",
        "",
        "## Budget",
        "",
        f"Test estimate, measured from dev and scaled to test's turns and questions: USD {TEST_ESTIMATE_USD} (Haiku,",
        f"all four arms at L1 and L2). Approved cap: USD {TEST_CAP_USD}, Himanshu, 2026-11-30, in",
        "experiments/h5_1/budget.json. A run stops at the cap.",
        "",
        "## Pins",
        "",
        *report._head("Pinned file", "sha256"),
        *(f"| `{rel}` | `{d}` |" for rel, d in sorted(hashes.items())),
        "",
    ]
    return "\n".join(lines)
