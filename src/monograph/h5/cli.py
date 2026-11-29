"""`monograph h5 ...`: fetch, build, sessions, probe, run, score, prereg, estimate (docs/h5/PLAN.md)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer

from monograph import wiring

h5_app = typer.Typer(no_args_is_help=True, help="H5: temporal graph memory beats chat history.")
Root = Annotated[Path, typer.Option("--root", help="Repository root.")]

EXPERIMENT = "H5"

if TYPE_CHECKING:
    from monograph.h5.run import MemoryFactory


@h5_app.command("fetch")
def fetch_cmd(
    root: Root = Path(),
    offline: Annotated[bool, typer.Option(help="Read the caches only (fail on a cache miss).")] = False,
) -> None:
    """Fetch (or read from the caches) the label histories, recalls, renames and filler; write fixtures/h5/."""
    import httpx

    from monograph.extract.sources.dailymed import DailyMedClient, SplCache
    from monograph.temporal import fetch as f

    raw = wiring.raw_dir(root)
    http = httpx.Client(timeout=120.0, follow_redirects=True)
    if offline:
        from monograph.graph.cli import _Offline

        http = _Offline()  # type: ignore[assignment]
    client = DailyMedClient(http, SplCache(raw / "spl"), 0.5, time.sleep, time.monotonic)
    cache = f.HistoryCache(raw / f.HISTORY_DIR)
    labels = f.fetch_labels(client, cache, f.label_candidates(raw / "spl"), typer.echo)
    recalls = f.select_recalls(f.read_enforcement(raw))
    typer.echo(f"{len(recalls)} recalls")
    renames = f.check_renames(f.h2_aliases(root))
    typer.echo(f"{len(renames)} organization renames checked against the H2 alias data")
    world = {
        "labels": labels,
        "recalls": recalls,
        "organizations": renames,
        "products": f.h8_products(root),
        "sources": {
            "labels": "DailyMed spls/{SETID}/history.json and getFile.cfm?type=zip&setid=&version=",
            "recalls": "openFDA drug enforcement (cached by the H6 ingest)",
            "organizations": "H2 alias data (names real, order and dates synthetic)",
            "products": "fixtures/h8/reference.json",
        },
    }
    typer.echo(f"wrote {f.write_json(root / f.WORLD, world)} ({client.network_calls} DailyMed calls)")
    filler = {
        "sections": f.filler_sections(raw / "spl", {lab["set_id"] for lab in labels}),
        "events": f.filler_events(raw),
    }
    chars = sum(len(x["text"]) for x in filler["sections"] + filler["events"])
    typer.echo(f"wrote {f.write_json(root / f.FILLER, filler)} ({chars} characters of filler)")


RESPONSES = Path("data/h5/responses")
BUDGET_FILE = Path("experiments/h5/budget.json")
PROBE_STOP_AT = 0.95


@h5_app.command("build")
def build_cmd(root: Root = Path()) -> None:
    """Write the event stream (fixtures/h5/stream.json) and the questions with gold (fixtures/h5/questions.json)."""
    from collections import Counter

    from monograph.h5 import data

    scripts, questions = data.build(root)
    events = sum(len(s.events) for s in scripts)
    notes = Counter(e.note for s in scripts for e in s.events)
    typer.echo(f"wrote {data.STREAM}: {len(scripts)} scripts, {events} events {dict(sorted(notes.items()))}")
    by = Counter((q["split"], q["type"]) for q in questions)
    typer.echo(f"wrote {data.QUESTIONS}: {len(questions)} questions {dict(sorted(by.items()))}")


@h5_app.command("sessions")
def sessions_cmd(root: Root = Path()) -> None:
    """Calibrate every session's length with the token-counting endpoint; write fixtures/h5/sessions.json."""
    import anthropic

    from monograph.h5 import data
    from monograph.sessions.length import AnthropicCounter

    counter = AnthropicCounter(anthropic.Anthropic(max_retries=8), root / RESPONSES / "token_counts")
    plan = data.calibrate_sessions(root, counter, typer.echo)
    typer.echo(f"wrote {data.write(root / data.SESSIONS, plan)} ({counter.calls} token-counting calls)")


def memory_factory(arm: str, model: str, length: str, root: Path, llm: object | None = None) -> MemoryFactory:
    """The memory each session of an arm gets."""
    if arm == "C0":
        from monograph.memory.c0 import FullHistory

        return lambda script, session, questions: FullHistory(session, questions)
    raise typer.BadParameter(f"arm {arm} is not available yet")


def _run(
    root: Path,
    model: str,
    arm: str,
    length: str,
    split: str,
    workers: int,
    only: list[str] | None = None,
    exploratory: bool = False,
) -> list[dict[str, object]]:
    """One configuration on one split. A test run, and an exploratory run (outside the verdict, docs/h5/DEVIATIONS.md),
    starts only from a clean tree and runs under its approved cap in experiments/h5/budget.json (phase `test` or
    `exploratory`)."""
    from typing import Any

    import anthropic

    from monograph.agent.llm import AnthropicToolClient, CachedToolClient, ToolResponseCache
    from monograph.h5 import data
    from monograph.h5.run import EXPLORATORY_L2, PROBE, Config, configs, run_config
    from monograph.qa.run import Writer

    config = Config(model, arm, length)
    if exploratory:
        allowed = [EXPLORATORY_L2] if split == "probe" else []
    else:
        allowed = [PROBE] if split == "probe" else configs()
    if config not in allowed or split not in ("probe", "dev", "test"):
        raise typer.BadParameter(f"{model} {arm} {length} {split} is not a pre-registered configuration")
    phase = "exploratory" if exploratory else ("test" if split == "test" else None)
    clean = wiring.require_clean_tree(root) if phase else None
    if split == "test":
        from monograph.h5 import pins

        drift = pins.frozen_drift(root)
        if drift:
            typer.echo(f"refusing the test run: PREREG frozen files changed or missing: {drift}", err=True)
            raise typer.Exit(1)
    scripts = [s for s in data.scripts(root) if s.split == split and (not only or s.id in only)]
    qs = [q for q in data.questions(root) if q["split"] == split and (not only or q["script"] in only)]
    sessions = data.sessions(scripts, qs, data.filler(root), length, data.manifest(root))
    writer = wiring.results_writer(root, EXPERIMENT, clean_commit=clean)
    write = Writer(writer.write)
    sdk = anthropic.Anthropic(max_retries=8)
    network: Any = AnthropicToolClient(sdk)
    extra: dict[str, Any] = {
        "questions_sha256": data.sha256_file(data.path(root, data.QUESTIONS)),
        "stream_sha256": data.sha256_file(data.path(root, data.STREAM)),
    }
    if exploratory:
        extra["exploratory"] = True
    guard = None
    if phase:
        from monograph.agent.budget import BudgetedClient, BudgetExceeded, open_guard

        try:
            guard = open_guard(root / BUDGET_FILE, root / "results" / "h5", "h5", phase, write)
        except BudgetExceeded as exc:
            typer.echo(f"refusing the {phase} run: {exc}", err=True)
            raise typer.Exit(1) from exc
        network = BudgetedClient(network, guard)
        extra["ledgered"] = True
    client = CachedToolClient(network, ToolResponseCache(root / RESPONSES / "agent"))
    factory = memory_factory(arm, model, length, root, (sdk, guard))
    totals = run_config(
        config,
        split,
        scripts,
        sessions,
        qs,
        factory,
        client,
        write,
        workers,
        typer.echo,
        extra,
    )
    if guard is not None and guard.tripped:
        typer.echo(
            f"stopped at the approved cap: {phase} spend USD {guard.spent:.2f} of USD {guard.cap.usd:.2f}", err=True
        )
    records = totals.records
    correct = sum(bool(r["correct"]) for r in records)
    cost = sum(float(r["cost_usd"]) for r in records if not r["from_cache"]) + float(totals.prepare_cost)
    typer.echo(
        f"{model} {arm} {length} {split}: {len(records)} questions, {correct} correct, "
        f"{client.network_calls} API calls, new spend USD {cost:.2f}"
    )
    return records


@h5_app.command("run")
def run_cmd(
    arm: Annotated[str, typer.Option(help="C0, C1, C2, C3 or C3-oracle")],
    length: Annotated[str, typer.Option(help="L1 or L2")],
    model: Annotated[str, typer.Option(help="claude-haiku-5-5 or claude-sonnet-5-5")],
    split: Annotated[str, typer.Option(help="dev or test")] = "dev",
    workers: Annotated[int, typer.Option(help="Sessions run concurrently.")] = 4,
    only: Annotated[list[str] | None, typer.Option("--only", help="Only these scripts.")] = None,
    root: Root = Path(),
) -> None:
    """Run one pre-registered configuration on one split (responses cached; results appended to results/h5)."""
    _run(root, model, arm, length, split, workers, only)


@h5_app.command("probe")
def probe_cmd(root: Root = Path()) -> None:
    """The floor probe: C0 with Haiku on the 24 probe questions. Stop if C0 scores 0.95 or more."""
    from monograph.h5.run import HAIKU

    records = _run(root, HAIKU, "C0", "probe", "probe", 1)
    for line in probe_lines(records):
        typer.echo(line)


@h5_app.command("probe-l2")
def probe_l2_cmd(root: Root = Path()) -> None:
    """Exploratory, outside the H5 verdict (docs/h5/DEVIATIONS.md, 2026-11-29): C0 with Haiku on the 24 probe
    questions at L2, from a clean tree under the approved exploratory cap."""
    from monograph.h5.run import HAIKU

    records = _run(root, HAIKU, "C0", "L2", "probe", 1, exploratory=True)
    for line in probe_lines(records)[:-1]:
        typer.echo(line)
    n = len(records)
    typer.echo(f"C0 accuracy at L2 (exploratory): {sum(bool(r['correct']) for r in records)}/{n}")


@h5_app.command("estimate-l2")
def estimate_l2_cmd(root: Root = Path()) -> None:
    """The exploratory L2 probe's cost, before it runs: each question's history measured with the token-counting
    endpoint, priced at Haiku's long-context rate with C0's cache layout, and the same with no cache hits at all."""
    import anthropic

    from monograph.h5 import data
    from monograph.h5.estimate import estimate
    from monograph.sessions.length import AnthropicCounter

    counter = AnthropicCounter(anthropic.Anthropic(max_retries=8), root / RESPONSES / "token_counts")
    scripts = [s for s in data.scripts(root) if s.split == "probe"]
    qs = [q for q in data.questions(root) if q["split"] == "probe"]
    sessions = data.sessions(scripts, qs, data.filler(root), "L2", data.manifest(root))
    for line in estimate(sessions[scripts[0].id], qs, counter):
        typer.echo(line)


def probe_lines(records: list[dict[str, object]]) -> list[str]:
    lines = []
    for t in ("M1", "M2", "M3", "M4", "M5", "M6"):
        rs = [r for r in records if r["type"] == t]
        lines.append(f"{t}: {sum(bool(r['correct']) for r in rs)}/{len(rs)}")
    acc = sum(bool(r["correct"]) for r in records) / len(records) if records else 0.0
    verdict = (
        "STOP: 0.95 or more, long chat history alone is enough" if acc >= PROBE_STOP_AT else "continue: under 0.95"
    )
    lines.append(
        f"C0 accuracy on the probe: {acc:.3f} ({sum(bool(r['correct']) for r in records)}/{len(records)}); {verdict}"
    )
    return lines
