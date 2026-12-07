"""In-memory event store (no database). Data is lost when the app stops."""
import csv
import io
import time
import threading
from collections import deque
from datetime import datetime

_events = deque(maxlen=5000)      # (timestamp, state, ear) kept only in RAM
_lock = threading.Lock()


def log(state, ear):
    with _lock:
        _events.append((time.time(), state, ear))


def _snapshot():
    with _lock:
        return list(_events)


def recent(limit=15):
    rows = [e for e in _snapshot() if e[1] in ("DROWSY", "SLEEPING")]
    if limit is not None:
        rows = rows[-limit:]
    rows = rows[::-1]                     # newest first
    return [
        {
            "time": datetime.fromtimestamp(t).strftime("%d-%b %H:%M:%S"),
            "state": s,
            "ear": round(e, 3) if e is not None else None,
        }
        for t, s, e in rows
    ]


def export_csv():
    """Return all recorded DROWSY/SLEEPING events as a CSV string."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["time", "state", "ear"])
    for row in recent(limit=None):
        writer.writerow([row["time"], row["state"], "" if row["ear"] is None else row["ear"]])
    return buf.getvalue()


def today_count():
    midnight = datetime.now().replace(
        hour=0, minute=0, second=0, microsecond=0
    ).timestamp()
    return sum(1 for t, s, _ in _snapshot() if s == "SLEEPING" and t >= midnight)


def per_bucket(bucket_min=15, hours=6):
    """Counts of SLEEPING and DROWSY events per time bucket (for the graph)."""
    bucket_min = max(1, min(60, int(bucket_min)))
    hours = max(1, min(24, int(hours)))
    now = time.time()
    start = now - hours * 3600
    size = bucket_min * 60
    first = int(start // size) * size
    keys = list(range(int(first), int(now) + 1, size))
    sleep = {k: 0 for k in keys}
    drowsy = {k: 0 for k in keys}
    for ts, state, _ in _snapshot():
        if ts < start or state not in ("SLEEPING", "DROWSY"):
            continue
        k = int(ts // size) * size
        if k in sleep:
            (sleep if state == "SLEEPING" else drowsy)[k] += 1
    return {
        "labels": [datetime.fromtimestamp(k).strftime("%H:%M") for k in keys],
        "sleeping": [sleep[k] for k in keys],
        "drowsy": [drowsy[k] for k in keys],
    }
