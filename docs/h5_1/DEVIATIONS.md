# H5.1 deviations

Append-only. Each entry is dated and says what departs from the H5.1 brief or docs/h5_1/PLAN.md, and why. Entries
are never edited or removed; a correction is a new entry.

## 2026-11-29: C3 ingests every turn, not only update turns

**Brief.** "Each update turn is extracted once by the same model into typed assertions."

**What changes.** C3 extracts every turn of the session, filler included, and the extractor decides when a turn
holds no assertion. An update-only cost is reported beside it as a sensitivity outside the verdict, counted from
the same run's calls on update turns.

**Why.** Update and filler turns arrive on the same channels from the same people; only the gold stream knows which
turns carry facts. Extracting only update turns would hand C3 a gold signal and make its ingestion cost
independent of session length, which would settle P1 before any run (about 0.09 of C0's cost against the 0.25
line, by a rough estimate, versus about 0.27 when every turn is read). Himanshu chose "every turn primary, with an
update-only sensitivity" on 2026-11-29, before PLAN.md was written.
