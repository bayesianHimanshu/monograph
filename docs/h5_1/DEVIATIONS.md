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

## 2026-11-30: test runs Haiku only; Sonnet stays on dev

**Brief.** "Sonnet runs C0 and C3 at L2, if the estimate allows." "If Sonnet pushes the total above USD 40,
propose Sonnet on M2 to M5 only."

**What changes.** The test split runs Haiku only (all four arms at L1 and L2). Sonnet's evidence is its dev runs
on s01 at L2 (C0 30 questions, 29 correct, USD 3.75; C3 30 questions, 30 correct, USD 4.61), reported as dev
results. `monograph h5_1 run` refuses a Sonnet configuration on test.

**Why.** The test estimate measured from dev was USD 110.16 (Haiku 34.72, Sonnet 75.44). The brief's fallback,
Sonnet on M2 to M5 only, trims C0's question cost but not C3's ingestion, which is paid per session whatever the
questions: it still came to USD 97.60. Offered that, Sonnet on M2 to M5 in 3 of the 9 sessions (USD 55.68), Haiku
only (USD 34.72) or full Sonnet (USD 110.16), Himanshu chose Haiku only on 2026-11-30, with a test cap of
USD 40.00. Sonnet never entered the verdict, so the verdict is unchanged.
