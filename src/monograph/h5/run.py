"""Running H5: configurations, and one configuration (model, arm, length) on one split.

* `claude-haiku-5-5`: C0, C1, C2, C3 and C3-oracle at L1 and L2.
* `claude-sonnet-5-5`: C0 and C3 at L2.
* The floor probe: Haiku, C0, the probe script at its medium length.

Questions of one session run in order (C0's next question reads the previous one's history prefix from the prompt
cache); sessions run in parallel. Each question goes through the shared agent loop with the arm's memory; each
answer is scored and written as one `h5.run` line. What an arm does before its questions (C1's summaries, C3's
extraction) is written as `h5.prepare` lines with its cost, so cost per correct answer counts it.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol

from monograph.agent.arms import Arm
from monograph.agent.budget import BudgetExceeded
from monograph.agent.llm import AGENT_SETTINGS, ToolClient
from monograph.agent.loop import AgentLoop
from monograph.h5.score import score
from monograph.memory.answer import PROMPT_VERSIONS, H5Answer, sha256, system_prompt
from monograph.sessions.generate import Session, history_text
from monograph.temporal.events import Script

HAIKU, SONNET = "claude-haiku-5-5", "claude-sonnet-5-5"
MODELS: tuple[str, ...] = (HAIKU, SONNET)
HAIKU_ARMS: tuple[str, ...] = ("C0", "C1", "C2", "C3", "C3-oracle")
SONNET_ARMS: tuple[str, ...] = ("C0", "C3")
METRIC = "h5"

Writer = Callable[[str, Any, dict[str, Any]], None]


@dataclass(frozen=True, slots=True)
class Config:
    model: str
    arm: str
    length: str

    @property
    def tag(self) -> str:
        return f"h5/{self.arm}"


def configs() -> list[Config]:
    out = [Config(HAIKU, a, length) for length in ("L1", "L2") for a in HAIKU_ARMS]
    return out + [Config(SONNET, a, "L2") for a in SONNET_ARMS]


PROBE = Config(HAIKU, "C0", "probe")
# Outside the H5 verdict: the probe questions at L2, added after the rule ended H5 (docs/h5/DEVIATIONS.md).
EXPLORATORY_L2 = Config(HAIKU, "C0", "L2")


class Memory(Protocol):
    """One arm's memory of one session."""

    def prepare(self) -> list[dict[str, Any]]:
        """Work done as turns arrive (summaries, extraction): one record per model call or step, with its cost."""
        ...

    def for_question(self, question: Mapping[str, Any]) -> tuple[Arm, Any]:
        """The arm (tools) and the first message's content for one question."""
        ...

    def annotate(self, record: dict[str, Any], question: Mapping[str, Any]) -> None:
        """Arm-specific details on the question's record (for example retrieved turns)."""
        ...


MemoryFactory = Callable[[Script, Session, Sequence[Mapping[str, Any]]], Memory]


@dataclass
class Totals:
    records: list[dict[str, Any]] = field(default_factory=list)
    prepare_cost: Decimal = Decimal(0)
    stopped: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)


def run_config(
    config: Config,
    split: str,
    scripts: Sequence[Script],
    sessions: Mapping[str, Session],
    questions: Sequence[Mapping[str, Any]],
    memory: MemoryFactory,
    client: ToolClient,
    write: Writer,
    workers: int = 4,
    log: Callable[[str], None] = print,
    extra: Mapping[str, Any] | None = None,
    metric: str = METRIC,
) -> Totals:
    system = system_prompt(config.arm)
    versions = {"base": PROMPT_VERSIONS["base"], config.arm: PROMPT_VERSIONS[config.arm]}
    common = {
        "model": config.model,
        "arm": config.arm,
        "length": config.length,
        "split": split,
        **(extra or {}),
    }
    totals = Totals()

    def one_script(script: Script) -> None:
        if totals.stopped:
            return
        session = sessions[script.id]
        qs = sorted((q for q in questions if q["script"] == script.id), key=lambda q: (q["at"], q["id"]))
        try:
            mem = memory(script, session, qs)
            for step in mem.prepare():
                write(f"{metric}.prepare", float(step.get("cost_usd", 0)), {**common, "script": script.id, **step})
                with totals.lock:
                    totals.prepare_cost += Decimal(str(step.get("cost_usd", "0")))
            for q in qs:
                if totals.stopped:
                    return
                arm, content = mem.for_question(q)
                loop = AgentLoop(
                    client, arm, config.model, system, AGENT_SETTINGS, tag=config.tag, answer_model=H5Answer
                )
                t = loop.run(f"{q['id']}/{config.length}", content)
                record = t.as_dict()
                at = datetime.fromisoformat(q["at"])
                record.update(
                    {
                        **common,
                        "script": script.id,
                        "question_id": q["id"],
                        "type": q["type"],
                        "form": q["form"],
                        "entity_type": q["entity_type"],
                        "attribute": q["attribute"],
                        "at": q["at"],
                        "question": q["text"],
                        "gold": q["gold"],
                        "stale": q.get("stale", []),
                        "retracted": q.get("retracted", []),
                        "variant": q.get("variant"),
                        "history_turns": len(session.history(at)),
                        "history_chars": len(history_text(session, at)),
                        "session_sha256": session.sha256(),
                        "prompt_versions": versions,
                        "system_prompt_sha256": sha256(system),
                        "tools_sha256": arm.tools_hash(),
                        "settings": AGENT_SETTINGS.as_dict(),
                    }
                )
                mem.annotate(record, q)
                record.update(score(q, record.get("answer")))
                write(f"{metric}.run", 1.0 if record["correct"] else 0.0, record)
                with totals.lock:
                    totals.records.append(record)
                    n = len(totals.records)
                    if n % 10 == 0 or n == len(questions):
                        acc = sum(r["correct"] for r in totals.records) / n
                        log(
                            f"{config.model} {config.arm} {config.length} {split}: {n}/{len(questions)},"
                            f" accuracy so far {acc:.2f}"
                        )
        except BudgetExceeded as exc:
            with totals.lock:
                first = not totals.stopped
                totals.stopped = True
            if first:
                write(f"{metric}.budget_stop", 0.0, {**common, "script": script.id, "reason": str(exc)})
                log(f"{config.arm} {config.model} {split}: stopped at the spend cap: {exc}")
        except Exception as exc:  # an API or connection failure: logged, not scored, rerun later
            write(
                f"{metric}.error",
                0.0,
                {**common, "script": script.id, "error": f"{type(exc).__name__}: {str(exc)[:500]}"},
            )
            log(f"{config.arm} {config.model} {script.id}: {type(exc).__name__}: {str(exc)[:200]}")

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for future in [pool.submit(one_script, s) for s in scripts]:
            future.result()
    return totals
