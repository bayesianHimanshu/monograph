"""Length control: the target history at a script's last question, and the token estimate it is measured with."""

from __future__ import annotations

TARGET_TOKENS: dict[str, int] = {
    "L1": 30_000,
    "L2": 150_000,
    "probe": 75_000,  # the floor probe's medium length
}
LENGTHS: tuple[str, ...] = ("L1", "L2")
CHARS_PER_TOKEN = 4


def estimate_tokens(text: str) -> int:
    """Characters / 4: approximate; the input tokens C0 actually used are reported next to it."""
    return len(text) // CHARS_PER_TOKEN
