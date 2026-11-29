# H5 deviations

Append-only. Each entry is dated, says what departs from docs/h5/PLAN.md, and why. Entries are never edited or
removed; a correction is a new entry.

## 2026-11-29: an exploratory L2 probe, after the rule ended H5 at L1

**What.** One extra run, added after the second floor probe ended H5 under the agreed rule (C0 scored 24/24 at
about 150K tokens, so H5 ends at the probe; see PLAN.md, "Second floor probe (v2), and the end of H5"). The run is
the same 24 probe questions, C0 (full history with caching) on Haiku (`claude-haiku-5-5`), on the probe script
rendered at L2 (target 800K real tokens, calibrated with the token-counting endpoint like every other L2 session).

**Status.** Exploratory. It is outside the H5 verdict: it cannot reopen H5, change the probe's outcome, or count
toward any prediction (P1 to P4). It was not in the plan and was added after the stopping rule fired. Its result
is recorded beside the two probes as a finding about long-context history at L2, nothing more.

**Why.** The probes left L2 open: the 800K sessions were built and calibrated, but the rule ended H5 before any
run at L2. This run checks whether full history still holds at that length.

**Session.** The 24 probe questions belong to the probe script, which until now had only its probe length (about
150K tokens); the calibrated L2 sessions (785K to 796K tokens) belong to the dev and test scripts, whose questions
are different and must not be spent. So the probe script gets one new L2 session, `probe/L2`, calibrated by the
same procedure and target (800K, 3% tolerance) as the other L2 sessions. It is a new entry in
fixtures/h5/sessions.json; every existing entry is unchanged. The update turns are the same as at the probe
length; only the filler grows.

**Budget.** The cost is estimated before the run. If the estimate is above USD 5, no run. Otherwise it runs from a
clean tree under an exploratory cap of USD 5 (`exploratory` in experiments/h5/budget.json, approved by Himanshu on
2026-11-29), with every API call reserved and charged against that cap by the spend guard used for test runs.
