"""H5.1's PREREG writer and the test split's configurations (no API, no database)."""

from __future__ import annotations

import re

from monograph.h5_1 import prereg
from monograph.h5_1.cli import configs
from monograph.validate.prereg import FROZEN_ROW, PATH_REF
from tests.test_h5_1_report import _records


def test_test_runs_haiku_only_and_dev_keeps_sonnet_at_l2() -> None:
    test, dev = configs("test"), configs("dev")
    assert {c.model for c in test} == {"claude-haiku-5-5"}
    assert len(test) == 8
    sonnet = [c for c in dev if c.model == "claude-sonnet-5-5"]
    assert {(c.arm, c.length) for c in sonnet} == {("C0", "L2"), ("C3", "L2")}


def _questions() -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for split in ("dev", "test"):
        for t, gold in (
            ("M1", {"value": "closed"}), ("M2", {"value": "open"}), ("M3", {"values": ["b", "a"]}),
            ("M4", {"value": "open"}), ("M5", {"decision": "yes"}), ("M6", {"source": "Lena Park"}),
        ):  # fmt: skip
            out += [{"split": split, "type": t, "gold": gold, "id": f"{split}-{t}-{i}"} for i in range(3)]
    return out


def test_prereg_states_the_ceiling_marks_predictions_and_pins() -> None:
    hashes = {"experiments/h5_1/frozen/stream.json": "a" * 64}
    text = prereg.render(_records(), _questions(), hashes, prereg.settings_snapshot())
    assert "**M1, M2, M4, M5, M6**" in text
    assert "P2 and P3 therefore use **M3**" in text
    for p in ("**P1, cost:**", "**P2, accuracy:**", "**P3, crossover:**", "**P4, bottleneck:**", "**P5:**"):
        assert p in text
    assert dict(FROZEN_ROW.findall(text)) == hashes
    assert "| test | M3 | 3 | `a, b` | 3 | 1.00 |" in text
    assert chr(0x2014) not in text


def test_prereg_backticks_only_pinned_or_h5_1_doc_paths() -> None:
    text = prereg.render(_records(), _questions(), {}, prereg.settings_snapshot())
    for ref in PATH_REF.findall(text):
        assert re.match(r"(experiments/h5_1/frozen/|docs/h5_1/)", ref), ref
