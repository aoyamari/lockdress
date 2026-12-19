"""Summarize one load-test dir: pgbench per-txn latencies + sampler lock data."""
import glob
import json
import sys
from pathlib import Path

d = Path(sys.argv[1])
s_ms, e_ms = map(int, (d / "migration_window_ms").read_text().split())
lat = []  # (end_epoch_ms, latency_ms)
for fn in glob.glob(str(d / "pgbench_log*")):
    for line in open(fn):
        p = line.split()
        lat.append((int(p[4]) * 1000 + int(p[5]) // 1000, int(p[2]) / 1000))
in_win = [l for t, l in lat if s_ms <= t <= e_ms + 2000]
samples = [json.loads(x) for x in open(d / "locks.jsonl")]
ok = [x for x in samples if "waiting" in x]
modes = sorted({m["mode"] for x in ok for m in x["strong_locks"]})
summary = {
    "migration_ms": e_ms - s_ms,
    "txns_total": len(lat),
    "txns_in_window": len(in_win),
    "max_latency_ms": round(max(l for _, l in lat), 1),
    "txns_over_100ms": sum(1 for _, l in lat if l > 100),
    "txns_over_500ms": sum(1 for _, l in lat if l > 500),
    "samples": len(samples),
    "sampler_errors": len(samples) - len(ok),
    "samples_with_waiters": sum(1 for x in ok if x["waiting"] > 0),
    "blocked_backend_ms": sum(x["waiting"] for x in ok) * 100,
    "max_waiters": max((x["waiting"] for x in ok), default=0),
    "max_single_wait_ms": max((x["max_wait_ms"] for x in ok), default=0),
    "strong_lock_modes_seen_on_orders": modes,
}
(d / "summary.json").write_text(json.dumps(summary, indent=2))
print(json.dumps(summary))
