"""The H5 fixtures and what is derived from them: scripts, questions, filler, and the rendered sessions.

`fixtures/h5/world.json` and `fixtures/h5/filler.json` come from `monograph h5 fetch`; `monograph h5 build` writes
`fixtures/h5/stream.json` (the scripts: entities, events, update turns) and `fixtures/h5/questions.json` (questions
and gold). Sessions are rendered from those deterministically (`monograph h5 sessions` writes their manifest,
`fixtures/h5/sessions.json`: turns, estimated tokens and a sha256 per script and length). Once the PREREG froze
them, every run reads the pinned copies under experiments/h5/frozen/.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from monograph.sessions.generate import Session, history_text, render
from monograph.sessions.length import TARGET_TOKENS, TokenCounter, calibrate
from monograph.temporal.events import Script
from monograph.temporal.questions import generate
from monograph.temporal.stream import build_scripts, load_scripts, scripts_json

FIXTURES = Path("fixtures/h5")
WORLD = FIXTURES / "world.json"
FILLER = FIXTURES / "filler.json"
STREAM = FIXTURES / "stream.json"
QUESTIONS = FIXTURES / "questions.json"
SESSIONS = FIXTURES / "sessions.json"
FROZEN = Path("experiments/h5/frozen")
PER_TYPE = {"probe": 4, "dev": 5, "test": 5}


def frozen(root: Path) -> bool:
    return (root / FROZEN / "stream.json").exists()


def path(root: Path, live: Path) -> Path:
    """A fixture a run reads: the pinned copy once the PREREG froze it."""
    pinned = root / FROZEN / live.name
    return pinned if frozen(root) else root / live


def read(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8"))


def write(p: Path, data: Any) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    return p


def build(root: Path) -> tuple[list[Script], list[dict[str, Any]]]:
    scripts = build_scripts(read(root / WORLD))
    questions = [q for s in scripts for q in generate(s, PER_TYPE[s.split])]
    write(root / STREAM, scripts_json(scripts))
    write(root / QUESTIONS, {"questions": questions})
    return scripts, questions


def scripts(root: Path) -> list[Script]:
    return load_scripts(read(path(root, STREAM)))


def questions(root: Path) -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = read(path(root, QUESTIONS))["questions"]
    return data


def filler(root: Path) -> dict[str, Any]:
    data: dict[str, Any] = read(path(root, FILLER))
    return data


def lengths_for(split: str) -> tuple[str, ...]:
    """The probe script's L2 session is for the exploratory L2 probe only (docs/h5/DEVIATIONS.md, 2026-11-29)."""
    return ("probe", "L2") if split == "probe" else ("L1", "L2")


def manifest(root: Path) -> dict[str, Any]:
    data: dict[str, Any] = read(path(root, SESSIONS))
    return data


def sessions(
    ss: Sequence[Script],
    qs: Sequence[Mapping[str, Any]],
    fill: Mapping[str, Any],
    length: str,
    plan: Mapping[str, Any],
) -> dict[str, Session]:
    """Each script rendered at `length` with the filler budget the manifest `plan` calibrated for it."""
    out = {}
    for s in ss:
        entry = plan[f"{s.id}/{length}"]
        session = render(s, [q for q in qs if q["script"] == s.id], fill, length, int(entry["filler_chars"]))
        if session.sha256() != entry["sha256"]:
            raise ValueError(f"{s.id}/{length} does not render as the manifest recorded")
        out[s.id] = session
    return out


def calibrate_sessions(root: Path, counter: TokenCounter, log: Any = print) -> dict[str, Any]:
    """Calibrate every script at its lengths against the token-counting endpoint; return the manifest."""
    ss, qs, fill = scripts(root), questions(root), filler(root)
    out: dict[str, Any] = {}
    for s in ss:
        mine = [q for q in qs if q["script"] == s.id]
        last = max(datetime.fromisoformat(q["at"]) for q in mine)
        for length in lengths_for(s.split):

            def text(
                chars: int, s: Script = s, mine: list[dict[str, Any]] = mine, length: str = length, last: Any = last
            ) -> str:
                return history_text(render(s, mine, fill, length, chars), last)

            cal = calibrate(text, TARGET_TOKENS[length], counter)
            session = render(s, mine, fill, length, cal.filler_chars)
            out[f"{s.id}/{length}"] = {
                "filler_chars": cal.filler_chars,
                "tokens_at_last_question": cal.tokens,
                "target_tokens": cal.target,
                "calibration_rounds": cal.rounds,
                "token_count_model": "claude-haiku-5-5",
                "turns": len(session.turns),
                "update_turns": sum(t.kind == "update" for t in session.turns),
                "history_chars_at_last_question": len(history_text(session, last)),
                "sha256": session.sha256(),
            }
            log(
                f"{s.id}/{length}: {cal.tokens} tokens (target {cal.target}, {cal.rounds} rounds),"
                f" {len(session.turns)} turns"
            )
    return out


def sha256_file(p: Path) -> str:
    import hashlib

    return hashlib.sha256(p.read_bytes()).hexdigest()
