# Lockdress morning report

Built from 26 ledger records only. 0 migrations × 0 iteration(s); 26 steps done, 0 completed steps repeated, 0 re-invocations answered from the ledger.

## What went wrong overnight

- nothing: no failed step, no crash, no rejected cell

## Per migration

Observed wait ms = sum of each blocked traffic query's longest observed lock wait; ranges are min–max over every run of every iteration. Pass: ≤ 500 ms observed and ≤ 250 ms per query in every run.

| migration | outcome | runs | before: observed / max wait ms | after: observed / max wait ms | verify | squawk (lock rules) | squawk vs rehearsal |
|---|---|---|---|---|---|---|---|

## Tirion in the loop (fresh rewrite per iteration)

- no Tirion step in this ledger
- deadline: 26 step(s) skipped after LOCKDRESS_NIGHT_DEADLINE_EPOCH

## Crash recovery

- no crash rehearsal in this ledger
- orchestrator kill -9 resumes: 0 step(s) interrupted and redone, 0 completed step(s) repeated

## Pull requests and Sonar gate (check-run on head SHA)

- no PR published from this ledger
