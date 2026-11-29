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

from monograph.sessions.generate import Session, history_tokens, render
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
    return ("probe",) if split == "probe" else ("L1", "L2")


def sessions(
    ss: Sequence[Script], qs: Sequence[Mapping[str, Any]], fill: Mapping[str, Any], length: str
) -> dict[str, Session]:
    return {s.id: render(s, [q for q in qs if q["script"] == s.id], fill, length) for s in ss}


def manifest(root: Path) -> dict[str, Any]:
    ss, qs, fill = scripts(root), questions(root), filler(root)
    out: dict[str, Any] = {}
    for s in ss:
        mine = [q for q in qs if q["script"] == s.id]
        last = max(datetime.fromisoformat(q["at"]) for q in mine)
        for length in lengths_for(s.split):
            session = render(s, mine, fill, length)
            out[f"{s.id}/{length}"] = {
                "turns": len(session.turns),
                "update_turns": sum(t.kind == "update" for t in session.turns),
                "tokens_at_last_question_est": history_tokens(session, last),
                "sha256": session.sha256(),
            }
    return out


def sha256_file(p: Path) -> str:
    import hashlib

    return hashlib.sha256(p.read_bytes()).hexdigest()
