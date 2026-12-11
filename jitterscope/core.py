"""Core analysis for QNX JitterScope.

Input trace format (CSV or JSON lines), one event per row:
    ts_ns,thread,priority,event,period_ns,deadline_ns
event is one of: release, start, finish, block, unblock, pulse, msg_send, msg_recv
Timestamps are nanoseconds from a monotonic clock (QNX ClockTime(CLOCK_MONOTONIC)).
"""
from __future__ import annotations
import csv, json, statistics
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path

@dataclass
class Event:
    ts_ns: int
    thread: str
    priority: int
    event: str
    period_ns: int = 0
    deadline_ns: int = 0

@dataclass
class ThreadStats:
    thread: str
    priority: int
    jobs: int = 0
    period_ns: int = 0
    deadline_ns: int = 0
    response_ns: list = field(default_factory=list)   # release -> finish
    exec_ns: list = field(default_factory=list)       # start -> finish
    release_jitter_ns: list = field(default_factory=list)
    deadline_misses: int = 0

    def summary(self) -> dict:
        def agg(xs):
            if not xs:
                return {"min": None, "mean": None, "max": None, "p99": None}
            s = sorted(xs)
            return {"min": s[0], "mean": round(statistics.fmean(s), 1),
                    "max": s[-1], "p99": s[min(len(s) - 1, int(0.99 * len(s)))]}
        return {
            "thread": self.thread, "priority": self.priority, "jobs": self.jobs,
            "period_ns": self.period_ns or None, "deadline_ns": self.deadline_ns or None,
            "response_ns": agg(self.response_ns), "exec_ns": agg(self.exec_ns),
            "release_jitter_ns": agg(self.release_jitter_ns),
            "deadline_misses": self.deadline_misses,
            "deadline_miss_rate": round(self.deadline_misses / self.jobs, 4) if self.jobs else 0.0,
        }

def load_trace(path: str | Path) -> list[Event]:
    path = Path(path)
    events: list[Event] = []
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return events
    if text.startswith("{") or path.suffix in (".jsonl", ".ndjson"):
        for line in text.splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            events.append(Event(int(r["ts_ns"]), str(r["thread"]), int(r.get("priority", 0)),
                                str(r["event"]), int(r.get("period_ns", 0) or 0),
                                int(r.get("deadline_ns", 0) or 0)))
    else:
        for r in csv.DictReader(text.splitlines()):
            events.append(Event(int(r["ts_ns"]), str(r["thread"]), int(r.get("priority") or 0),
                                str(r["event"]), int(r.get("period_ns") or 0),
                                int(r.get("deadline_ns") or 0)))
    events.sort(key=lambda e: e.ts_ns)
    return events

def analyze(events: list[Event]) -> dict:
    stats: dict[str, ThreadStats] = {}
    open_release: dict[str, deque] = defaultdict(deque)
    open_start: dict[str, deque] = defaultdict(deque)
    last_release: dict[str, int] = {}
    # priority-inversion windows: a lower-priority thread running (start..finish)
    # while a higher-priority job is released but not finished.
    running: dict[str, tuple[int, int]] = {}   # thread -> (start_ts, priority)
    pending: dict[str, tuple[int, int]] = {}   # thread -> (release_ts, priority)
    inversions = []

    for e in events:
        st = stats.setdefault(e.thread, ThreadStats(e.thread, e.priority))
        st.priority = max(st.priority, e.priority)
        if e.period_ns:
            st.period_ns = e.period_ns
        if e.deadline_ns:
            st.deadline_ns = e.deadline_ns
        if e.event == "release":
            if e.thread in last_release and st.period_ns:
                expected = last_release[e.thread] + st.period_ns
                st.release_jitter_ns.append(abs(e.ts_ns - expected))
            last_release[e.thread] = e.ts_ns
            open_release[e.thread].append(e.ts_ns)
            pending[e.thread] = (e.ts_ns, e.priority)
        elif e.event == "start":
            open_start[e.thread].append(e.ts_ns)
            running[e.thread] = (e.ts_ns, e.priority)
            for other, (rel_ts, prio) in pending.items():
                if other != e.thread and prio > e.priority and rel_ts <= e.ts_ns:
                    inversions.append({
                        "waiting_thread": other, "waiting_priority": prio,
                        "running_thread": e.thread, "running_priority": e.priority,
                        "window_start_ns": e.ts_ns,
                        "note": "higher-priority job pending while lower-priority thread starts; "
                                "check priority inheritance / fixed-priority channel flags",
                    })
        elif e.event == "finish":
            st.jobs += 1
            if open_release[e.thread]:
                resp = e.ts_ns - open_release[e.thread].popleft()
                st.response_ns.append(resp)
                if st.deadline_ns and resp > st.deadline_ns:
                    st.deadline_misses += 1
            if open_start[e.thread]:
                st.exec_ns.append(e.ts_ns - open_start[e.thread].popleft())
            running.pop(e.thread, None)
            pending.pop(e.thread, None)

    threads = [stats[k].summary() for k in sorted(stats, key=lambda k: -stats[k].priority)]
    total_jobs = sum(t["jobs"] for t in threads)
    total_misses = sum(t["deadline_misses"] for t in threads)
    worst = None
    for t in threads:
        if t["response_ns"]["max"] is not None and (worst is None or t["response_ns"]["max"] > worst["response_ns"]["max"]):
            worst = t
    verdict = "PASS"
    if total_misses:
        verdict = "DEADLINE MISS"
    elif inversions:
        verdict = "PRIORITY-INVERSION RISK"
    return {
        "tool": "qnx-jitterscope", "target": "QNX SDP 8.0 (QNX Everywhere)",
        "events": len(events), "threads": threads,
        "total_jobs": total_jobs, "total_deadline_misses": total_misses,
        "worst_response_thread": worst["thread"] if worst else None,
        "priority_inversion_windows": inversions[:50],
        "priority_inversion_count": len(inversions),
        "verdict": verdict,
    }

def histogram(values: list[int], buckets: int = 10, width: int = 40) -> str:
    if not values:
        return "(no data)"
    lo, hi = min(values), max(values)
    if lo == hi:
        return f"{lo} ns | {'#' * width} {len(values)}"
    step = (hi - lo) / buckets
    counts = [0] * buckets
    for v in values:
        counts[min(buckets - 1, int((v - lo) / step))] += 1
    peak = max(counts) or 1
    lines = []
    for i, c in enumerate(counts):
        a, b = int(lo + i * step), int(lo + (i + 1) * step)
        lines.append(f"{a:>12}-{b:<12} ns | {'#' * int(width * c / peak):<{width}} {c}")
    return "\n".join(lines)

def render_text(report: dict, events: list[Event]) -> str:
    out = [f"QNX JitterScope report  target={report['target']}",
           f"events={report['events']} jobs={report['total_jobs']} "
           f"deadline_misses={report['total_deadline_misses']} verdict={report['verdict']}", ""]
    for t in report["threads"]:
        r, x, j = t["response_ns"], t["exec_ns"], t["release_jitter_ns"]
        out.append(f"[{t['thread']}] prio={t['priority']} jobs={t['jobs']} "
                   f"period={t['period_ns']} deadline={t['deadline_ns']} misses={t['deadline_misses']}")
        out.append(f"  response ns  min={r['min']} mean={r['mean']} p99={r['p99']} max={r['max']}")
        out.append(f"  exec     ns  min={x['min']} mean={x['mean']} p99={x['p99']} max={x['max']}")
        out.append(f"  jitter   ns  min={j['min']} mean={j['mean']} p99={j['p99']} max={j['max']}")
    if report["priority_inversion_count"]:
        out += ["", f"Priority-inversion risk windows: {report['priority_inversion_count']}"]
        for inv in report["priority_inversion_windows"][:5]:
            out.append(f"  {inv['waiting_thread']}(prio {inv['waiting_priority']}) waiting while "
                       f"{inv['running_thread']}(prio {inv['running_priority']}) runs @ {inv['window_start_ns']} ns")
    # response-time histogram for the worst thread
    resp = defaultdict(list)
    rel = defaultdict(deque)
    for e in events:
        if e.event == "release":
            rel[e.thread].append(e.ts_ns)
        elif e.event == "finish" and rel[e.thread]:
            resp[e.thread].append(e.ts_ns - rel[e.thread].popleft())
    if report["worst_response_thread"] in resp:
        out += ["", f"Response-time histogram: {report['worst_response_thread']}",
                histogram(resp[report["worst_response_thread"]])]
    return "\n".join(out) + "\n"
