# Lockdress morning report

Built from 1318 ledger records only. 12 migrations × 32 iteration(s); 841 steps done, 0 completed steps repeated, 0 re-invocations answered from the ledger.

## What went wrong overnight

- rejected by Verifier: `c03_fk_validate` iteration 15: oltp r1: 1437.4 ms observed, max wait 191.6 ms, rc 0
- rejected by Verifier: `c03_fk_validate` iteration 24: longread r1: 1017.6 ms observed, max wait 190.8 ms, rc 0
- rejected by Verifier: `c03_fk_validate` iteration 28: longread r1: 665.2 ms observed, max wait 79.1 ms, rc 0
- rejected by Verifier: `c04_check_validate` iteration 29: longread r1: 675.2 ms observed, max wait 112.7 ms, rc 0
- rejected by Verifier: `c05_set_not_null` iteration 4: longread r1: 542.3 ms observed, max wait 203 ms, rc 0; idle r1: 783.3 ms observed, max wait 170.8 ms, rc 0
- rejected by Verifier: `c05_set_not_null` iteration 29: longread r1: 4113.7 ms observed, max wait 1463.1 ms, rc 0
- needs-human: `c07_alter_type` (alter-column-type) — not rewritten automatically (lint LD005)
- needs-human: `c08_volatile_default` (volatile-default) — not rewritten automatically (lint LD006)
- needs-human: `c09_backfill_update` (backfill) — not rewritten automatically (lint LD007)
- static linter blind spot: squawk passes `c09_backfill_update` but the rehearsal measured blocking
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 1: 'safe' migration still blocked traffic under longread (19494.6 ms observed, max wait 2437.3 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 2: 'safe' migration still blocked traffic under longread (22837.8 ms observed, max wait 3234.0 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 3: 'safe' migration still blocked traffic under longread (19956.2 ms observed, max wait 2495.4 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 4: 'safe' migration still blocked traffic under idle (20770.7 ms observed, max wait 2597.1 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 5: 'safe' migration still blocked traffic under longread (30143.0 ms observed, max wait 3768.6 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 6: 'safe' migration still blocked traffic under idle (18886.1 ms observed, max wait 2361.5 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 7: 'safe' migration still blocked traffic under longread (19831.5 ms observed, max wait 2479.5 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 8: 'safe' migration still blocked traffic under idle (21225.9 ms observed, max wait 2695.6 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 9: 'safe' migration still blocked traffic under longread (18480.7 ms observed, max wait 2317.5 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 10: 'safe' migration still blocked traffic under longread (70808.5 ms observed, max wait 8852.2 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 11: 'safe' migration still blocked traffic under idle (18902.3 ms observed, max wait 2391.0 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 12: 'safe' migration still blocked traffic under idle (21073.0 ms observed, max wait 2635.1 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 13: 'safe' migration still blocked traffic under idle (21402.2 ms observed, max wait 2675.7 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 14: 'safe' migration still blocked traffic under idle (21711.4 ms observed, max wait 2714.4 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 15: 'safe' migration still blocked traffic under idle (21414.6 ms observed, max wait 2677.4 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 16: 'safe' migration still blocked traffic under longread (47224.1 ms observed, max wait 5985.5 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 17: 'safe' migration still blocked traffic under idle (20680.0 ms observed, max wait 2585.5 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 18: 'safe' migration still blocked traffic under idle (19955.9 ms observed, max wait 2495.4 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 19: 'safe' migration still blocked traffic under idle (17353.4 ms observed, max wait 2171.3 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 20: 'safe' migration still blocked traffic under longread (19710.5 ms observed, max wait 2464.4 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 21: 'safe' migration still blocked traffic under longread (64802.9 ms observed, max wait 8123.1 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 22: 'safe' migration still blocked traffic under idle (19702.8 ms observed, max wait 2471.9 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 23: 'safe' migration still blocked traffic under longread (19859.7 ms observed, max wait 2483.4 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 24: 'safe' migration still blocked traffic under longread (19781.6 ms observed, max wait 2474.1 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 25: 'safe' migration still blocked traffic under longread (19442.2 ms observed, max wait 2430.9 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 26: 'safe' migration still blocked traffic under idle (20019.4 ms observed, max wait 2505.4 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 27: 'safe' migration still blocked traffic under idle (19674.0 ms observed, max wait 2459.9 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 28: 'safe' migration still blocked traffic under idle (20065.2 ms observed, max wait 2508.7 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 29: 'safe' migration still blocked traffic under longread (17792.6 ms observed, max wait 2225.7 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 30: 'safe' migration still blocked traffic under longread (19575.3 ms observed, max wait 2447.9 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 31: 'safe' migration still blocked traffic under idle (19374.4 ms observed, max wait 2422.7 ms): needs lock_timeout + retry
- 'safe' migration blocked traffic: `c11_safe_nullable_column` iteration 32: 'safe' migration still blocked traffic under idle (19868.6 ms observed, max wait 2484.6 ms): needs lock_timeout + retry
- static linter blind spot: squawk passes `c11_safe_nullable_column` but the rehearsal measured blocking
- fresh Tirion rewrite rejected by Verifier: `c04_check_validate` iteration 4
- fresh Tirion rewrite rejected by Verifier: `c04_check_validate` iteration 10
- fresh Tirion rewrite rejected by Verifier: `c06_set_not_null_sql` iteration 12
- fresh Tirion rewrite rejected by Verifier: `c03_fk_validate` iteration 15
- fresh Tirion rewrite rejected by Verifier: `c04_check_validate` iteration 16
- fresh Tirion rewrite rejected by Verifier: `c04_check_validate` iteration 22
- fresh Tirion rewrite rejected by Verifier: `c04_check_validate` iteration 28

## Per migration

Observed wait ms = sum of each blocked traffic query's longest observed lock wait; ranges are min–max over every run of every iteration. Pass: ≤ 500 ms observed and ≤ 250 ms per query in every run.

| migration | outcome | runs | before: observed / max wait ms | after: observed / max wait ms | verify | squawk (lock rules) | squawk vs rehearsal |
|---|---|---|---|---|---|---|---|
| c01_index_plain | rewritten+verified | 96 + 96 | 5676–81850.6 / 711–10247.1 | 0–2.4 / 0–1.6 | 0 diff | require-concurrent-index-creation | agree (flagged, blocked) |
| c02_unique_index_sql | rewritten+verified | 96 + 96 | 0–24297.6 / 0–6105.1 | 0 / 0 | 0 diff | require-concurrent-index-creation | agree (flagged, blocked) |
| c03_fk_validate | rejected | 96 + 96 | 2304.5–44380.8 / 288.9–5635.7 | 0–1437.4 / 0–191.6 | 0 diff | adding-foreign-key-constraint, constraint-missing-not-valid | agree (flagged, blocked) |
| c04_check_validate | rejected | 96 + 96 | 919.5–23166.7 / 115.5–2896.3 | 0–675.2 / 0–112.7 | 0 diff | constraint-missing-not-valid | agree (flagged, blocked) |
| c05_set_not_null | rejected | 96 + 96 | 1279.1–45478.6 / 161.5–5800.1 | 0–4113.7 / 0–1463.1 | 0 diff | adding-not-nullable-field | agree (flagged, blocked) |
| c06_set_not_null_sql | rewritten+verified | 96 + 96 | 0–58615.6 / 0–7379.8 | 0–264.7 / 0–36.7 | 0 diff | adding-not-nullable-field | agree (flagged, blocked) |
| c07_alter_type | needs-human | 96 + 0 | 10052.4–110128 / 1257.5–13767.2 | - / - | - | changing-column-type | agree (flagged, blocked) |
| c08_volatile_default | needs-human | 96 + 0 | 30444–121504 / 3806.5–15188.8 | - / - | - | adding-field-with-default | agree (flagged, blocked) |
| c09_backfill_update | needs-human | 96 + 0 | 47537.9–185747 / 6074.5–23384.6 | - / - | - | clean | **squawk missed it** (no lock rule, rehearsal blocked) |
| c10_safe_cic | safe | 96 + 0 | 0 / 0 | - / - | - | clean | agree (clean, no blocking) |
| c11_safe_nullable_column | safe (blocked under load) | 96 + 0 | 0–70808.5 / 0–8852.2 | - / - | - | clean | **squawk missed it** (no lock rule, rehearsal blocked) |
| c12_safe_index_new_table | safe | 96 + 0 | 0 / 0 | - / - | - | clean | agree (clean, no blocking) |

## Tirion in the loop (fresh rewrite per iteration)

| iteration | migration | outcome | tokens in / out | est. USD | diagnose | verifier |
|---|---|---|---|---|---|---|
| 1 | c01_index_plain | candidate (completed) | 32978 / 13399 | 0.0090 | different | ok |
| 2 | c02_unique_index_sql | candidate (completed) | 55141 / 22040 | 0.0150 | different | ok |
| 3 | c03_fk_validate | candidate (completed) | 33276 / 27987 | 0.0160 | different | ok |
| 4 | c04_check_validate | candidate (completed) | 58672 / 26872 | 0.0166 | different | **rejected** |
| 5 | c05_set_not_null | candidate (completed) | 33458 / 22591 | 0.0135 | different | ok |
| 6 | c06_set_not_null_sql | candidate (completed) | 46246 / 48655 | 0.0275 | different | ok |
| 7 | c01_index_plain | candidate (completed) | 56477 / 11405 | 0.0070 | different | ok |
| 8 | c02_unique_index_sql | candidate (completed) | 44500 / 16072 | 0.0095 | different | ok |
| 9 | c03_fk_validate | candidate (completed) | 33198 / 19720 | 0.0115 | different | ok |
| 10 | c04_check_validate | candidate (completed) | 48443 / 30857 | 0.0180 | different | **rejected** |
| 11 | c05_set_not_null | candidate (completed) | 33735 / 28730 | 0.0176 | different | ok |
| 12 | c06_set_not_null_sql | candidate (completed) | 33134 / 37837 | 0.0214 | different | **rejected** |
| 13 | c01_index_plain | candidate (completed) | 44695 / 7572 | 0.0048 | different | ok |
| 14 | c02_unique_index_sql | candidate (completed) | 32788 / 8173 | 0.0051 | different | ok |
| 15 | c03_fk_validate | candidate (completed) | 33631 / 35082 | 0.0204 | different | **rejected** |
| 16 | c04_check_validate | candidate (completed) | 73753 / 23553 | 0.0140 | different | **rejected** |
| 17 | c05_set_not_null | candidate (completed) | 33450 / 33655 | 0.0192 | different | ok |
| 18 | c06_set_not_null_sql | candidate (completed) | 47080 / 19009 | 0.0124 | different | ok |
| 19 | c01_index_plain | candidate (completed) | 45039 / 22992 | 0.0133 | different | ok |
| 20 | c02_unique_index_sql | candidate (completed) | 81105 / 14266 | 0.0087 | different | ok |
| 21 | c03_fk_validate | candidate (completed) | 47699 / 38650 | 0.0221 | different | ok |
| 22 | c04_check_validate | candidate (completed) | 33252 / 6024 | 0.0044 | different | **rejected** |
| 23 | c05_set_not_null | candidate (completed) | 59626 / 49357 | 0.0280 | different | ok |
| 24 | c06_set_not_null_sql | candidate (completed) | 33293 / 28557 | 0.0174 | different | ok |
| 25 | c01_index_plain | candidate (completed) | 32878 / 7739 | 0.0048 | different | ok |
| 26 | c02_unique_index_sql | candidate (completed) | 69099 / 11908 | 0.0078 | different | ok |
| 27 | c03_fk_validate | candidate (completed) | 33309 / 35990 | 0.0204 | different | ok |
| 28 | c04_check_validate | candidate (completed) | 33293 / 6064 | 0.0044 | different | **rejected** |
| 29 | c05_set_not_null | candidate (completed) | 87456 / 51436 | 0.0294 | different | ok |
| 30 | c06_set_not_null_sql | candidate (completed) | 33062 / 41658 | 0.0235 | different | ok |
| 31 | c01_index_plain | candidate (completed) | 44516 / 14351 | 0.0085 | different | ok |
| 32 | c02_unique_index_sql | candidate (completed) | 32826 / 11031 | 0.0067 | different | ok |
- total est. cost $0.4582 over 32 Tirion run(s); candidates live in runs/<name>/tirion/, corpus/ is never overwritten
- deadline: 364 step(s) skipped after LOCKDRESS_NIGHT_DEADLINE_EPOCH

## Crash recovery

- `c01_index_plain` (tirion rewrite) **client-check** at `waiting for writers before build`: invalid after crash: ix_orders_customer_created; naive retry left invalid: none; recovery converged, fingerprint = clean: yes
- `c01_index_plain` (tirion rewrite) **postmaster** at `waiting for writers before build`: invalid after crash: ix_orders_customer_created; naive retry left invalid: none; recovery converged, fingerprint = clean: yes
- orchestrator kill -9 resumes: 0 step(s) interrupted and redone, 0 completed step(s) repeated

## Pull requests and Sonar gate (check-run on head SHA)

- no PR published from this ledger
