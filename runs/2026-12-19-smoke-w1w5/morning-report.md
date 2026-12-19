# Lockdress morning report

Built from 54 ledger records only. 12 migrations × 2 iteration(s); 27 steps done, 0 completed steps repeated, 0 re-invocations answered from the ledger.

## What went wrong overnight

- needs-human: `c07_alter_type` (alter-column-type) — not rewritten automatically (lint LD005)
- needs-human: `c08_volatile_default` (volatile-default) — not rewritten automatically (lint LD006)
- needs-human: `c09_backfill_update` (backfill) — not rewritten automatically (lint LD007)
- static linter blind spot: squawk passes `c09_backfill_update` but the rehearsal measured blocking
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 1: 'safe' migration still blocked traffic under idle (17469.1 ms observed, max wait 2184.3 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 2: 'safe' migration still blocked traffic under longread (19700.2 ms observed, max wait 2463.4 ms): needs lock_timeout + retry
- static linter blind spot: squawk passes `c11_safe_nullable_column` but the rehearsal measured blocking

## Per migration

Observed wait ms = sum of each blocked traffic query's longest observed lock wait; ranges are min–max over every run of every iteration. Pass: ≤ 500 ms observed and ≤ 250 ms per query in every run.

| migration | outcome | runs | before: observed / max wait ms | after: observed / max wait ms | verify | squawk (lock rules) | squawk vs rehearsal |
|---|---|---|---|---|---|---|---|
| c01_index_plain | rewritten+verified | 6 + 6 | 420.6–882.5 / 53.7–111.4 | 0 / 0 | 0 diff | require-concurrent-index-creation | agree (flagged, blocked) |
| c02_unique_index_sql | rewritten+verified | 6 + 6 | 543–796.3 / 68.5–101.4 | 0–0.7 / 0–0.7 | 0 diff | require-concurrent-index-creation | agree (flagged, blocked) |
| c03_fk_validate | rewritten+verified | 6 + 6 | 195.3–648.6 / 25.8–82.1 | 0–17.3 / 0–3.3 | 0 diff | adding-foreign-key-constraint, constraint-missing-not-valid | agree (flagged, blocked) |
| c04_check_validate | rewritten+verified | 6 + 6 | 0–20376.5 / 0–2547.4 | 0–1.5 / 0–1.3 | 0 diff | constraint-missing-not-valid | agree (flagged, blocked) |
| c05_set_not_null | rewritten+verified | 6 + 6 | 0–19057.7 / 0–2383.8 | 0–13.4 / 0–2.3 | 0 diff | adding-not-nullable-field | agree (flagged, blocked) |
| c06_set_not_null_sql | rewritten+verified | 6 + 6 | 0–19009.6 / 0–2378.7 | 0–0.4 / 0–0.4 | 0 diff | adding-not-nullable-field | agree (flagged, blocked) |
| c07_alter_type | needs-human | 6 + 0 | 1181–21344.3 / 150–2668.6 | - / - | - | changing-column-type | agree (flagged, blocked) |
| c08_volatile_default | needs-human | 6 + 0 | 3572.2–22773.6 / 447–2847.9 | - / - | - | adding-field-with-default | agree (flagged, blocked) |
| c09_backfill_update | needs-human | 6 + 0 | 4166.8–5861 / 603–773.8 | - / - | - | clean | **squawk missed it** (no lock rule, rehearsal blocked) |
| c10_safe_cic | safe | 6 + 0 | 0 / 0 | - / - | - | clean | agree (clean, no blocking) |
| c11_safe_nullable_column | safe (blocked under load) | 6 + 0 | 0–19700.2 / 0–2463.4 | - / - | - | clean | **squawk missed it** (no lock rule, rehearsal blocked) |
| c12_safe_index_new_table | safe | 6 + 0 | 0 / 0 | - / - | - | clean | agree (clean, no blocking) |

## Tirion in the loop (fresh rewrite per iteration)

| iteration | migration | outcome | tokens in / out | est. USD | diagnose | verifier |
|---|---|---|---|---|---|---|
| 1 | c01_index_plain | candidate (completed) | 45371 / 2146 | 0.0026 | different | ok |
| 2 | c02_unique_index_sql | candidate (completed) | 44159 / 10626 | 0.0087 | different | ok |
- total est. cost $0.0112 over 2 Tirion run(s); candidates live in runs/<name>/tirion/, corpus/ is never overwritten
- deadline: 0 step(s) skipped after LOCKDRESS_NIGHT_DEADLINE_EPOCH

## Crash recovery

- `c01_index_plain` (tirion rewrite) **client-check** at `waiting for writers before build`: invalid after crash: ix_orders_customer_created; naive retry left invalid: none; recovery converged, fingerprint = clean: yes
- `c01_index_plain` (tirion rewrite) **postmaster** at `waiting for writers before build`: invalid after crash: ix_orders_customer_created; naive retry left invalid: none; recovery converged, fingerprint = clean: yes
- orchestrator kill -9 resumes: 0 step(s) interrupted and redone, 0 completed step(s) repeated

## Pull requests and Sonar gate (check-run on head SHA)

- no PR published from this ledger
