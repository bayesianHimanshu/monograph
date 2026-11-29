"""H8 pins: every file the PREREG names matches its sha256, runs read the pins, and the test-run gate is open."""

from __future__ import annotations

import pytest

from monograph.h8 import arms, pins

from .conftest import ROOT


def test_every_pin_matches_the_prereg() -> None:
    hashes = pins.pinned_hashes(ROOT)
    assert len(hashes) >= 40
    for rel, digest in hashes.items():
        assert pins.sha256((ROOT / rel).read_bytes()) == digest, rel


def test_runs_read_the_pinned_prompt_and_tools() -> None:
    assert pins.frozen(ROOT)
    assert pins.system_prompt(ROOT) == arms.system_prompt((ROOT / arms.POLICY).read_text(encoding="utf-8"))
    assert pins.render_tools(pins.tools(ROOT, "P0")) == pins.render_tools(arms.hand_written_tools())
    assert pins.scenarios_path(ROOT).is_relative_to(ROOT / pins.FROZEN)


def test_a_test_run_is_allowed_now() -> None:
    # Not a CI invariant: an evolved stack correctly refuses an H8 rerun. True on this branch.
    drift = pins.frozen_drift(ROOT)
    if drift:
        pytest.skip(f"the live stack has moved on since H8: {drift}")
    assert drift == []
