"""`monograph h5_1 ...`: build, run, score, estimate, prereg (docs/h5_1/PLAN.md).

The report is `monograph report h5_1`."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

import typer

from monograph import wiring

h5_1_app = typer.Typer(no_args_is_help=True, help="H5.1: the crossover where a temporal fact store pays.")
Root = Annotated[Path, typer.Option("--root", help="Repository root.")]

EXPERIMENT = "H5_1"
RESPONSES = Path("data/h5_1/responses")
BUDGET_FILE = Path("experiments/h5_1/budget.json")
SPLITS = ("dev", "test")
PG_DEFAULT = "postgresql://monograph:monograph@localhost:55432/monograph"

if TYPE_CHECKING:
    from monograph.h5.run import Config, MemoryFactory


def configs(split: str = "dev") -> list[Config]:
    """The pre-registered configurations of a split. Sonnet runs C0 and C3 at L2 on dev only: its test estimate
    took the total past USD 40 and test is Haiku only (docs/h5_1/DEVIATIONS.md, 2026-11-30)."""
    from monograph.h5.run import HAIKU, SONNET, Config

    out = [Config(HAIKU, a, length) for length in ("L1", "L2") for a in ("C0", "C1", "C3", "C3-oracle")]
    return out if split == "test" else out + [Config(SONNET, a, "L2") for a in ("C0", "C3")]


def admin_dsn() -> str:
    return os.environ.get("MONOGRAPH_PG_DSN", PG_DEFAULT)


def log_connection() -> Any:
    """A connection to the H5.1 log database (created if missing; never dropped)."""
    import psycopg

    from monograph.ablation.load import with_database
    from monograph.temporal.log import DATABASE

    with psycopg.connect(admin_dsn(), autocommit=True) as c:
        if not c.execute("SELECT 1 FROM pg_database WHERE datname = %s", [DATABASE]).fetchone():
            c.execute(f'CREATE DATABASE "{DATABASE}"')
    return psycopg.connect(with_database(admin_dsn(), DATABASE), autocommit=True)


def extractor(root: Path, client: Any, model: str) -> Any:
    import json

    from monograph.core.instances import Instantiator
    from monograph.core.vocab import Vocabulary
    from monograph.extract.config import SETTINGS
    from monograph.temporal.extract import Extractor, Prompts
    from monograph.validate.shacl_side import ShaclValidator

    spec = wiring.build_spec()
    schema = json.loads((wiring.generated_dir(root) / wiring.H5_1_EXTRACTION_SCHEMA_FILE).read_text(encoding="utf-8"))
    shacl = ShaclValidator(wiring.shapes_graph(root), wiring.mapper(spec, Vocabulary()))
    return Extractor(client, model, SETTINGS, Prompts.build(schema), Instantiator(spec), shacl)


def memory_factory(
    arm: str, model: str, length: str, split: str, run_id: str, root: Path, llm: Any, connect: Callable[[], Any]
) -> MemoryFactory:
    """The memory each session of an arm gets. `llm` is the structured-output client (summaries, extraction);
    `connect` opens a connection to the log database (one per session: sessions run in parallel)."""
    from monograph.extract.config import SETTINGS

    if arm == "C0":
        from monograph.memory.c0 import FullHistory

        return lambda script, session, questions: FullHistory(session, questions)
    if arm == "C1":
        from monograph.memory.c1 import RollingSummary

        return lambda script, session, questions: RollingSummary(session, questions, llm, model, SETTINGS)
    if arm in ("C3", "C3-oracle"):
        from monograph.memory.c3 import LogMemory
        from monograph.temporal.log import PostgresStore, TemporalLog

        ext = extractor(root, llm, model) if arm == "C3" else None

        def make(script: Any, session: Any, questions: Any) -> LogMemory:
            log = TemporalLog(PostgresStore(connect()), f"{arm}/{model}/{length}/{split}/{script.id}/{run_id}")
            return LogMemory(arm, script, session, questions, log, ext)

        return make
    raise typer.BadParameter(f"unknown arm {arm}")


def _run(
    root: Path, model: str, arm: str, length: str, split: str, workers: int, only: list[str] | None = None
) -> list[dict[str, object]]:
    import anthropic

    from monograph.agent.llm import AnthropicToolClient, CachedToolClient, ToolResponseCache
    from monograph.extract.llm import AnthropicClient, CachedClient, ResponseCache
    from monograph.h5 import data
    from monograph.h5.run import Config, run_config
    from monograph.qa.run import Writer

    config = Config(model, arm, length)
    if split not in SPLITS or config not in configs(split):
        raise typer.BadParameter(f"{model} {arm} {length} {split} is not a pre-registered configuration")
    clean = wiring.require_clean_tree(root) if split == "test" else None
    if split == "test":
        from monograph.h5_1 import pins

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
    structured: Any = AnthropicClient(sdk)
    extra: dict[str, Any] = {
        "questions_sha256": data.sha256_file(data.path(root, data.QUESTIONS)),
        "stream_sha256": data.sha256_file(data.path(root, data.STREAM)),
    }
    guard = None
    if split == "test":
        from monograph.agent.budget import BudgetedClient, BudgetExceeded, open_guard
        from monograph.h5_1.budget_llm import BudgetedLlmClient

        try:
            guard = open_guard(root / BUDGET_FILE, root / "results" / "h5_1", "h5_1", "test", write)
        except BudgetExceeded as exc:
            typer.echo(f"refusing the test run: {exc}", err=True)
            raise typer.Exit(1) from exc
        network = BudgetedClient(network, guard)
        structured = BudgetedLlmClient(structured, guard)
        extra["ledgered"] = True
    client = CachedToolClient(network, ToolResponseCache(root / RESPONSES / "agent"))
    llm = CachedClient(structured, ResponseCache(root / RESPONSES / "structured"))
    factory = memory_factory(arm, model, length, split, writer.run_id, root, llm, log_connection)
    totals = run_config(
        config, split, scripts, sessions, qs, factory, client, write, workers, typer.echo, extra, "h5_1"
    )
    if guard is not None and guard.tripped:
        typer.echo(
            f"stopped at the approved cap: test spend USD {guard.spent:.2f} of USD {guard.cap.usd:.2f}", err=True
        )
    records = totals.records
    correct = sum(bool(r["correct"]) for r in records)
    typer.echo(
        f"{model} {arm} {length} {split}: {len(records)} questions, {correct} correct, "
        f"{client.network_calls + llm.network_calls} API calls, ingestion USD {totals.prepare_cost:.2f}"
    )
    return records


@h5_1_app.command("build")
def build_cmd(root: Root = Path()) -> None:
    """Check what H5.1 reuses: every dev and test session renders as the manifest recorded at L1 and L2, the
    gold-populated log answers every question with its gold, and the question types' answer balance."""
    from collections import Counter

    from monograph.h5 import data
    from monograph.temporal.ingest import populate_oracle
    from monograph.temporal.log import MemoryStore, TemporalLog

    scripts = [s for s in data.scripts(root) if s.split in SPLITS]
    qs = [q for q in data.questions(root) if q["split"] in SPLITS]
    for length in ("L1", "L2"):
        sessions = data.sessions(scripts, qs, data.filler(root), length, data.manifest(root))
        typer.echo(f"{length}: {len(sessions)} sessions render as the manifest recorded")
    for s in scripts:
        log = TemporalLog(MemoryStore(), s.id)
        sessions = data.sessions([s], qs, data.filler(root), "L1", data.manifest(root))
        populate_oracle(log, s, sessions[s.id])
        if log.dropped:
            typer.echo(f"{s.id}: the stream's retractions do not all resolve: {log.dropped[:2]}", err=True)
            raise typer.Exit(1)
    typer.echo("the gold-populated logs resolve every retraction (tests check every answer)")
    for split in SPLITS:
        for t in ("M1", "M2", "M3", "M4", "M5", "M6"):
            mine = [q for q in qs if q["split"] == split and q["type"] == t]
            answers = Counter(str(q["gold"].get("value", q["gold"].get("decision", "-"))) for q in mine)
            top = answers.most_common(1)[0] if answers else ("-", 0)
            typer.echo(f"{split} {t}: {len(mine)} questions, most common answer {top[0]!r} x{top[1]}")


@h5_1_app.command("run")
def run_cmd(
    arm: Annotated[str, typer.Option(help="C0, C1, C3 or C3-oracle")],
    length: Annotated[str, typer.Option(help="L1 or L2")],
    model: Annotated[str, typer.Option(help="claude-haiku-5-5 or claude-sonnet-5-5")],
    split: Annotated[str, typer.Option(help="dev or test")] = "dev",
    workers: Annotated[int, typer.Option(help="Sessions run concurrently.")] = 3,
    only: Annotated[list[str] | None, typer.Option("--only", help="Only these scripts.")] = None,
    root: Root = Path(),
) -> None:
    """Run one pre-registered configuration on one split (responses cached; results appended to results/h5_1)."""
    _run(root, model, arm, length, split, workers, only)


@h5_1_app.command("score")
def score_cmd(split: Annotated[str, typer.Option(help="dev or test")] = "dev", root: Root = Path()) -> None:
    """Accuracy per type and the cost per arm, length and model, from results/h5_1 alone; then appends what the
    report needs beyond the run lines: C3's extraction precision and recall per session, and the worked examples'
    telling turns."""
    from monograph.h5 import data
    from monograph.h5_1 import score
    from monograph.h5_1.analysis import score_lines
    from monograph.h5_1.cost import METRIC
    from monograph.harness.results import read_results

    records = list(read_results(root / "results" / "h5_1"))
    for text in score_lines(records, split):
        typer.echo(text)
    scripts = {s.id: s for s in data.scripts(root) if s.split == split}
    qs = [q for q in data.questions(root) if q["split"] == split]
    rendered: dict[str, Any] = {}

    def sessions(length: str) -> Any:
        if length not in rendered:
            rendered[length] = data.sessions(list(scripts.values()), qs, data.filler(root), length, data.manifest(root))
        return rendered[length]

    writer = wiring.results_writer(root, EXPERIMENT)
    for (model, arm, length, _), by_script in sorted(score.c3_sessions(records, split).items()):
        for sid, prepare in sorted(by_script.items()):
            s = score.extraction_scores(prepare, scripts[sid], sessions(length)[sid])
            writer.write(
                f"{METRIC}.extraction",
                s["recall"],
                {"model": model, "arm": arm, "length": length, "split": split, "script": sid, **s},
            )
            typer.echo(
                f"{model} {arm} {length} {sid}: extraction precision {s['precision']}, recall {s['recall']}"
                f" ({s['true_positives']} of {s['gold_events']} events; {s['false_positives']} not in the stream)"
            )
    for q in score.example_questions(qs, split):
        example = score.example_line(q, scripts[q["script"]], sessions("L2")[q["script"]])
        writer.write(f"{METRIC}.example", q["id"], example)
    typer.echo(f"wrote the extraction scores and {len(score.example_questions(qs, split))} worked examples")


SONNET_DEV_SCRIPTS = ("s01",)  # Sonnet's dev runs: one script at L2 (docs/h5_1/PLAN.md, "Models and budget")


@h5_1_app.command("estimate")
def estimate_cmd(split: Annotated[str, typer.Option(help="dev or test")] = "test", root: Root = Path()) -> None:
    """The cost of every configuration on a split: measured from dev where dev has run it, else the prior."""
    from decimal import Decimal

    import anthropic

    from monograph.h5 import data
    from monograph.h5.run import SONNET
    from monograph.h5_1 import cost, estimate
    from monograph.harness.results import read_results
    from monograph.sessions.length import AnthropicCounter

    counter = AnthropicCounter(anthropic.Anthropic(max_retries=8), root / "data/h5/responses/token_counts")
    results = root / "results" / "h5_1"
    dev_runs = cost.sessions(cost.latest_runs(read_results(results), "dev")) if results.exists() else {}
    all_scripts = data.scripts(root)
    qs = [q for q in data.questions(root) if q["split"] == split]
    total = Decimal(0)
    by_model: dict[str, Decimal] = {}
    for config in configs(split):
        ids = [s.id for s in all_scripts if s.split == split]
        if split == "dev" and config.model == SONNET:
            ids = list(SONNET_DEV_SCRIPTS)
        scripts = [s for s in all_scripts if s.id in ids]
        mine = [q for q in qs if q["script"] in ids]
        sessions = data.sessions(scripts, mine, data.filler(root), config.length, data.manifest(root))
        key = (config.model, config.arm, config.length, "dev")
        if split == "test" and key in dev_runs:
            dev = dev_runs[key]
            dev_scripts = [s for s in all_scripts if s.id in dev]
            dev_qs = [q for q in data.questions(root) if q["script"] in dev]
            dev_sessions = data.sessions(dev_scripts, dev_qs, data.filler(root), config.length, data.manifest(root))

            def read(sess: Any, sq: list[dict[str, Any]]) -> int:
                from datetime import datetime

                last = max(datetime.fromisoformat(q["at"]) for q in sq)
                return sum(t.at < last for t in sess.turns)

            turns_read = {s: read(dev_sessions[s], [q for q in dev_qs if q["script"] == s]) for s in dev}
            target = sum(read(sessions[s], [q for q in mine if q["script"] == s]) for s in sessions)
            line = estimate.measured(config, dev, turns_read, target, len(mine), len(sessions))
        else:
            line = estimate.prior(config, sessions, mine, counter)
        total += line.total
        by_model[config.model] = by_model.get(config.model, Decimal(0)) + line.total
        typer.echo(
            f"{config.model} {config.arm} {config.length}: {line.sessions} sessions, {line.questions} questions,"
            f" ingestion USD {line.ingestion:.2f} + questions USD {line.question_cost:.2f} = USD {line.total:.2f}"
            f" ({line.basis})"
        )
    for model, usd in by_model.items():
        typer.echo(f"{model}: USD {usd:.2f}")
    typer.echo(f"{split} total: USD {total:.2f} ({counter.calls} token-counting calls)")


@h5_1_app.command("prereg")
def prereg_cmd(root: Root = Path()) -> None:
    """Write docs/h5_1/PREREG.md and the pins under experiments/h5_1/frozen/, once, from a clean tree after dev."""
    from monograph.h5 import data
    from monograph.h5_1 import pins, prereg
    from monograph.harness.results import read_results

    path = root / pins.PREREG
    if path.exists():
        typer.echo(f"refusing: {path} exists; a PREREG is never rewritten (log a deviation instead)", err=True)
        raise typer.Exit(1)
    wiring.require_clean_tree(root)
    records = list(read_results(root / "results" / "h5_1"))
    if not any(r["details"].get("split") == "dev" for r in records):
        typer.echo("refusing: no dev results; the ceiling marks come from dev", err=True)
        raise typer.Exit(1)
    settings = prereg.settings_snapshot()
    hashes = pins.write_pins(root, prereg.extra_pins(settings))
    path.write_text(prereg.render(records, data.questions(root), hashes, settings), encoding="utf-8")
    typer.echo(f"wrote {path} with {len(hashes)} pins under {pins.FROZEN}")
