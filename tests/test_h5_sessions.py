"""H5 stage 2: the sessions (length, update turns, filler), C0's history blocks, and scoring."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from monograph.h5 import data
from monograph.h5.score import score, source_matches
from monograph.memory.c0 import FullHistory, history_blocks
from monograph.sessions.generate import Session, eligible, history_text, render
from monograph.temporal.events import Script

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def scripts() -> list[Script]:
    return data.scripts(ROOT)


@pytest.fixture(scope="module")
def questions() -> list[dict[str, Any]]:
    return data.questions(ROOT)


# ------------------------------------------------------------------------------------------- sessions


def _session(scripts: list[Script], questions: list[dict[str, Any]], sid: str, length: str) -> tuple[Script, Session]:
    s = next(x for x in scripts if x.id == sid)
    plan = data.read(ROOT / data.SESSIONS)[f"{sid}/{length}"]
    return s, render(s, [q for q in questions if q["script"] == sid], data.filler(ROOT), length, plan["filler_chars"])


@pytest.mark.parametrize("length", ["L1", "L2"])
def test_sessions_reach_their_length_and_keep_update_turns(
    scripts: list[Script], questions: list[dict[str, Any]], length: str
) -> None:
    s, session = _session(scripts, questions, "s01", length)
    last = max(datetime.fromisoformat(str(q["at"])) for q in questions if q["script"] == "s01")
    plan = data.read(ROOT / data.SESSIONS)[f"s01/{length}"]
    target = {"L1": 150_000, "L2": 800_000}[length]
    assert plan["target_tokens"] == target
    assert abs(plan["tokens_at_last_question"] - target) <= 0.03 * target  # counted with the endpoint
    assert plan["history_chars_at_last_question"] == len(history_text(session, last))
    updates = [t for t in session.turns if t.kind == "update"]
    assert [t.at for t in updates] == [u.time for u in s.turns]
    manifest = data.read(ROOT / data.SESSIONS)
    assert manifest[f"s01/{length}"]["sha256"] == session.sha256()


def test_update_turns_read_the_same_at_both_lengths(scripts: list[Script], questions: list[dict[str, Any]]) -> None:
    _, one = _session(scripts, questions, "s02", "L1")
    _, two = _session(scripts, questions, "s02", "L2")

    def bodies(session: Session) -> list[str]:  # the header carries the turn number, which differs
        return [t.text.split("\n", 1)[1] for t in session.turns if t.kind == "update"]

    assert bodies(one) == bodies(two)


def test_filler_never_mentions_a_session_entity(scripts: list[Script], questions: list[dict[str, Any]]) -> None:
    s, session = _session(scripts, questions, "s03", "L1")
    keys = [k.lower() for k in s.entities]
    for t in session.turns:
        if t.kind == "filler":
            assert not any(k in t.text.lower() for k in keys)
    assert eligible(s, data.filler(ROOT)["sections"])


# ------------------------------------------------------------------------------------------- C0


def test_c0_history_blocks_extend_the_previous_question_prefix(
    scripts: list[Script], questions: list[dict[str, Any]]
) -> None:
    _, session = _session(scripts, questions, "s01", "L1")
    qs = sorted((q for q in questions if q["script"] == "s01"), key=lambda q: str(q["at"]))
    cuts = sorted({datetime.fromisoformat(str(q["at"])) for q in qs})
    prev: list[dict[str, Any]] | None = None
    for q in qs:
        blocks = history_blocks(session, datetime.fromisoformat(str(q["at"])), cuts)
        assert sum("cache_control" in b for b in blocks) == 1
        assert "cache_control" in blocks[-1]
        if prev:
            assert [b["text"] for b in blocks[: len(prev)]] == [b["text"] for b in prev]
            assert len(blocks) - len(prev) <= 1  # the previous breakpoint is one block back at most
        prev = blocks
    arm, content = FullHistory(session, qs).for_question(qs[-1])
    assert [t["name"] for t in arm.tools] == ["submit_answer"]
    assert content[-1]["text"].startswith("Today is ")
    joined = "".join(b["text"] for b in content[:-1])
    assert all(t.text in joined for t in session.history(datetime.fromisoformat(str(qs[-1]["at"]))))


# ------------------------------------------------------------------------------------------- scoring


def test_scoring_classifies_stale_and_retracted() -> None:
    q = {
        "form": "value",
        "entity_type": "batch",
        "attribute": "status",
        "gold": {"value": "quarantined"},
        "stale": ["qa_review"],
        "retracted": ["on_hold"],
    }
    assert score(q, {"kind": "value", "value": "Quarantined"})["correct"]
    assert score(q, {"kind": "value", "value": "on hold"})["outcome"] == "retracted"
    assert score(q, {"kind": "value", "value": "QA review"})["outcome"] == "stale"
    assert score(q, {"kind": "value", "value": "released"})["outcome"] == "wrong"
    assert score(q, None)["outcome"] == "no_answer"
    assert score(q, {"kind": "decision", "decision": "yes"})["outcome"] == "wrong"


def test_scoring_values_decisions_and_provenance() -> None:
    m3 = {"form": "values", "entity_type": "label", "attribute": "version", "gold": {"values": ["6", "7"]}}
    assert score(m3, {"kind": "values", "values": ["v6", "version 7"]})["correct"]
    assert not score(m3, {"kind": "values", "values": ["7", "6"]})["correct"]
    m6 = {
        "form": "provenance",
        "entity_type": "batch",
        "attribute": "status",
        "gold": {"source": "Priya Nair", "learned_on": "2026-12-10"},
    }
    assert score(m6, {"kind": "provenance", "source": "Nair (QC lab)", "learned_on": "2026-12-10"})["correct"]
    assert not score(m6, {"kind": "provenance", "source": "Priya Nair", "learned_on": "2026-12-11"})["correct"]
    assert source_matches("QMS export", "the QMS export")
    assert not source_matches("QMS export", "Lena Park")
    org = {
        "form": "value",
        "entity_type": "organization",
        "attribute": "name",
        "gold": {"value": "SUN PHARMACEUTICAL INDUSTRIES"},
        "stale": [],
        "retracted": [],
    }
    assert score(org, {"kind": "value", "value": "Sun Pharmaceutical Industries, Inc."})["correct"]


# ------------------------------------------------------------------------------------------- the run path


def _gold_answer(q: dict[str, Any]) -> dict[str, Any]:
    g = q["gold"]
    if q["form"] == "value":
        return {"kind": "value", "value": g.get("display", g["value"])}
    if q["form"] == "values":
        return {"kind": "values", "values": g["values"]}
    if q["form"] == "decision":
        return {"kind": "decision", "decision": g["decision"], "reason": "rule"}
    return {"kind": "provenance", "source": g["source"], "learned_on": g["learned_on"]}


def test_c0_runs_a_session_in_order_through_the_shared_loop(
    scripts: list[Script], questions: list[dict[str, Any]]
) -> None:
    from monograph.agent.llm import FakeToolClient, ToolRequest, tool_use
    from monograph.h5.run import PROBE, run_config

    s = next(x for x in scripts if x.split == "probe")
    qs = [q for q in questions if q["script"] == s.id]
    session = render(s, qs, data.filler(ROOT), "probe", data.read(ROOT / data.SESSIONS)["probe/probe"]["filler_chars"])
    from monograph.memory.answer import question_message

    by_text = {question_message(q): q for q in qs}  # the date anchor tells repeated questions apart
    seen: list[str] = []

    def script(request: ToolRequest) -> tuple[list[dict[str, Any]], str]:
        content = request.messages[0]["content"]
        text = content[-1]["text"]
        seen.append(by_text[text]["id"])
        return [tool_use("submit_answer", _gold_answer(by_text[text]), "t1")], "tool_use"

    lines: list[tuple[str, Any, dict[str, Any]]] = []
    totals = run_config(
        PROBE,
        "probe",
        [s],
        {s.id: session},
        qs,
        lambda sc, se, q: FullHistory(se, q),
        FakeToolClient(script),
        lambda m, v, d: lines.append((m, v, d)),
        workers=1,
        log=lambda _: None,
    )
    assert len(totals.records) == len(qs) == 24
    assert all(r["correct"] for r in totals.records)
    assert seen == [q["id"] for q in sorted(qs, key=lambda q: (q["at"], q["id"]))]  # in session order
    assert {m for m, _, _ in lines} == {"h5.run"}
    r = totals.records[-1]
    assert r["history_chars"] > 100_000
    assert r["tools_sha256"]
    assert r["system_prompt_sha256"]


# ------------------------------------------------------------------------------------------- indirect references


def test_every_indirect_reference_resolves_to_one_entity(
    scripts: list[Script], questions: list[dict[str, Any]]
) -> None:
    """Read back from the rendered text alone: "the batch Tom mentioned on Tuesday" must name exactly one batch among
    Tom's update turns that day, "the Lamotrigine batch" exactly one batch, and "that batch" the only batch of the
    previous update turn."""
    import re
    from datetime import date, timedelta

    from monograph.sessions.templates import mentions

    for s in scripts[:4]:
        _, session = _session(scripts, questions, s.id, "probe" if s.split == "probe" else "L1")
        updates = [t for t in session.turns if t.kind == "update"]
        typed = {"batch": "batch", "deviation": "deviation", "OOS investigation": "oos", "recall": "recall"}
        seen = 0
        for i, t in enumerate(updates):
            turn = s.turns[i]
            today = turn.time.date()
            for noun, who, when in re.findall(
                r"the (batch|deviation|OOS investigation|recall) (\w+) mentioned"
                r" (yesterday|on \w+day|last \w+day)",
                t.text,
            ):
                seen += 1
                if when == "yesterday":
                    day = today - timedelta(days=1)
                else:
                    name = when.split()[-1]
                    day = next(
                        today - timedelta(days=n)
                        for n in range(1, 7)
                        if (today - timedelta(days=n)).strftime("%A") == name
                    )
                person = turn.source.name if who == "I" else ("Sam Okafor" if who == "you" else who)
                found = set()
                for j in range(i):
                    u = s.turns[j]
                    if u.time.date() == day and u.source.name.split()[0] == person.split()[0]:
                        found |= {k for k in mentions(s, u) if s.entities[k]["type"] == typed[noun]}
                assert len(found) == 1, (s.id, t.text[:200])
                assert isinstance(day, date)
            for product in re.findall(r"the ([A-Za-z][\w ,.-]*?) batch\b", t.text):
                hits = [
                    k for k, v in s.entities.items() if v["type"] == "batch" and v["product"].lower() == product.lower()
                ]
                if hits:
                    assert len(hits) == 1, (s.id, product)
            if re.search(r"\b(that|the same) batch\b", t.text):
                prev = {k for k in mentions(s, s.turns[i - 1]) if s.entities[k]["type"] == "batch"}
                assert len(prev) == 1, (s.id, t.text[:200])
        assert seen > 0, s.id
