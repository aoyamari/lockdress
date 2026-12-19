"""Sample pg_locks + pg_stat_activity every 100 ms on one DB, write JSONL until SIGTERM/SIGINT.

Usage: sampler.py <db> <out.jsonl>
"""
import json
import signal
import sys
import time

import psycopg

SQL = """
SELECT clock_timestamp(),
  (SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'),
  (SELECT coalesce(max(extract(epoch FROM clock_timestamp() - state_change)) * 1000, 0)
     FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'),
  (SELECT coalesce(json_agg(json_build_object('pid', l.pid, 'mode', l.mode, 'granted', l.granted,
                                              'app', a.application_name, 'query', left(a.query, 60))), '[]')
     FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid
     WHERE l.relation = 'orders'::regclass
       AND l.mode IN ('ShareLock','ShareUpdateExclusiveLock','ShareRowExclusiveLock','ExclusiveLock','AccessExclusiveLock'))
"""

stop = False


def _stop(*_):
    global stop
    stop = True


def main() -> None:
    db, out = sys.argv[1], sys.argv[2]
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    with psycopg.connect(f"host=127.0.0.1 port=55432 user=postgres dbname={db} application_name=lockdress-sampler",
                         autocommit=True) as conn, open(out, "w") as f:
        conn.execute("SET lock_timeout = '50ms'")
        while not stop:
            t0 = time.monotonic()
            try:
                ts, waiting, max_wait_ms, strong = conn.execute(SQL).fetchone()
                f.write(json.dumps({"ts": ts.isoformat(), "waiting": waiting,
                                    "max_wait_ms": round(float(max_wait_ms), 1), "strong_locks": strong}) + "\n")
            except psycopg.Error as e:  # sampler must never block on the table it watches
                f.write(json.dumps({"ts": time.time(), "error": str(e).strip()}) + "\n")
            f.flush()
            time.sleep(max(0.0, 0.1 - (time.monotonic() - t0)))


if __name__ == "__main__":
    main()
