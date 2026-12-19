# Lockdress morning report

Built from 82 ledger records only. 12 migrations × 2 iteration(s); 33 steps done, 2 completed steps repeated, 0 re-invocations answered from the ledger.

## What went wrong overnight

- crash recovered: `night|entry|c03_fk_validate|1m|tirion|i2` was interrupted 1× (kill -9 / restart) and completed on rerun; finished steps were not redone
- publisher crash recovered: `publish|c03_fk_validate|35840a80048e4ccd` died after `pushed`; the rerun reconciled with the remote (no second push, exactly one PR)
- needs-human: `c07_alter_type` (alter-column-type) — not rewritten automatically (lint LD005)
- needs-human: `c08_volatile_default` (volatile-default) — not rewritten automatically (lint LD006)
- needs-human: `c09_backfill_update` (backfill) — not rewritten automatically (lint LD007)
- static linter blind spot: squawk passes `c09_backfill_update` but the rehearsal measured blocking
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 1: 'safe' migration still blocked traffic under longread (18313.8 ms observed, max wait 2289.9 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 2: 'safe' migration still blocked traffic under idle (17860.4 ms observed, max wait 2233.3 ms): needs lock_timeout + retry
- static linter blind spot: squawk passes `c11_safe_nullable_column` but the rehearsal measured blocking

## Per migration

Observed wait ms = sum of each blocked traffic query's longest observed lock wait; ranges are min–max over every run of every iteration. Pass: ≤ 500 ms observed and ≤ 250 ms per query in every run.

| migration | outcome | runs | before: observed / max wait ms | after: observed / max wait ms | verify | squawk (lock rules) | squawk vs rehearsal |
|---|---|---|---|---|---|---|---|
| c01_index_plain | rewritten+verified | 6 + 6 | 6544.1–9033.9 / 819.5–1130.2 | 0 / 0 | 0 diff | require-concurrent-index-creation | agree (flagged, blocked) |
| c02_unique_index_sql | rewritten+verified | 6 + 6 | 485.5–840.7 / 63.3–106.5 | 0 / 0 | 0 diff | require-concurrent-index-creation | agree (flagged, blocked) |
| c03_fk_validate | rewritten+verified | 6 + 6 | 3845–5203.1 / 481.2–651.5 | 0–13.8 / 0–2.8 | 0 diff | adding-foreign-key-constraint, constraint-missing-not-valid | agree (flagged, blocked) |
| c04_check_validate | rewritten+verified | 6 + 6 | 1183.7–20360.3 / 149.1–2545.5 | 0–0.4 / 0–0.4 | 0 diff | constraint-missing-not-valid | agree (flagged, blocked) |
| c05_set_not_null | rewritten+verified | 6 + 6 | 1708.6–21283.9 / 214.2–2661 | 0–0.7 / 0–0.7 | 0 diff | adding-not-nullable-field | agree (flagged, blocked) |
| c06_set_not_null_sql | rewritten+verified | 6 + 6 | 0–18955.8 / 0–2370.5 | 0–1.9 / 0–1.9 | 0 diff | adding-not-nullable-field | agree (flagged, blocked) |
| c07_alter_type | needs-human | 6 + 0 | 11569.4–32243.3 / 1448.3–4031.2 | - / - | - | changing-column-type | agree (flagged, blocked) |
| c08_volatile_default | needs-human | 6 + 0 | 36374.8–57815.1 / 4548.2–7228.1 | - / - | - | adding-field-with-default | agree (flagged, blocked) |
| c09_backfill_update | needs-human | 6 + 0 | 55017.8–63941.3 / 6962–8125.7 | - / - | - | clean | **squawk missed it** (no lock rule, rehearsal blocked) |
| c10_safe_cic | safe | 6 + 0 | 0–0.9 / 0–0.9 | - / - | - | clean | agree (clean, no blocking) |
| c11_safe_nullable_column | safe (blocked under load) | 6 + 0 | 0–18313.8 / 0–2289.9 | - / - | - | clean | **squawk missed it** (no lock rule, rehearsal blocked) |
| c12_safe_index_new_table | safe | 6 + 0 | 0 / 0 | - / - | - | clean | agree (clean, no blocking) |

## Crash recovery

- `c01_index_plain` (tirion rewrite) **client-check** at `waiting for writers before build`: invalid after crash: ix_orders_customer_created; naive retry left invalid: none; recovery converged, fingerprint = clean: yes
- `c01_index_plain` (tirion rewrite) **postmaster** at `waiting for writers before build`: invalid after crash: ix_orders_customer_created; naive retry left invalid: none; recovery converged, fingerprint = clean: yes
- orchestrator kill -9 resumes: 1 step(s) interrupted and redone, 2 completed step(s) repeated

## Pull requests and Sonar gate (check-run on head SHA)

- PR #2 `lockdress/c01-index-plain-5b49c53`: created-pr, 1 rerun(s) reused it
  - round 0: head `cb8574bc4695` → gate **pass** (check-run conclusion success)
  - lane result: **pass** at head `cb8574bc4695`
- PR #3 `lockdress/c03-fk-validate-5b49c53`: created-pr, 1 rerun(s) reused it
  - round 0: head `3b5d7d1ff53c` → gate **pass** (check-run conclusion success)
  - lane result: **pass** at head `3b5d7d1ff53c`
- PR #4 `lockdress/c05-set-not-null-5b49c53`: created-pr
  - round 0: head `c7cc5fc27f9d` → gate **pass** (check-run conclusion success)
  - lane result: **pass** at head `c7cc5fc27f9d`
- PR #5 `lockdress/c13-fixlane-drill-5b49c53`: created-pr
  - round 0: head `52a57f151208` → gate **fail** (check-run conclusion failure)
  - fix round 1 pushed `6a3ff5910a18` (1 Sonar finding(s) sent to Tirion)
  - round 1: head `6a3ff5910a18` → gate **pass** (check-run conclusion success)
  - lane result: **pass** at head `6a3ff5910a18`
