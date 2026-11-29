"""`monograph h5 ...`: fetch, build, sessions, probe, run, score, prereg, estimate (docs/h5/PLAN.md)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Annotated

import typer

from monograph import wiring

h5_app = typer.Typer(no_args_is_help=True, help="H5: temporal graph memory beats chat history.")
Root = Annotated[Path, typer.Option("--root", help="Repository root.")]

EXPERIMENT = "H5"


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


@h5_app.command("build")
def build_cmd(root: Root = Path()) -> None:
    """Write the event stream (fixtures/h5/stream.json) and the questions with gold (fixtures/h5/questions.json)."""
    import json
    from collections import Counter

    from monograph.temporal.questions import generate
    from monograph.temporal.stream import build_scripts, scripts_json

    fixtures = root / "fixtures" / "h5"
    scripts = build_scripts(json.loads((fixtures / "world.json").read_text(encoding="utf-8")))
    per_type = {"probe": 4, "dev": 5, "test": 5}
    questions = [q for s in scripts for q in generate(s, per_type[s.split])]
    for name, payload in (("stream.json", scripts_json(scripts)), ("questions.json", {"questions": questions})):
        text = json.dumps(payload, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
        (fixtures / name).write_text(text, encoding="utf-8")
    notes = Counter(e.note for s in scripts for e in s.events)
    typer.echo(f"wrote stream.json: {len(scripts)} scripts {dict(sorted(notes.items()))}")
    typer.echo(f"wrote questions.json: {len(questions)} questions")
