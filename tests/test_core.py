import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jitterscope.core import Event, analyze, histogram
from jitterscope.cli import gen_sample
from jitterscope.core import load_trace

def ev(ts, th, prio, kind, period=0, deadline=0):
    return Event(ts, th, prio, kind, period, deadline)

def test_deadline_miss_detected():
    events = [ev(0, "control", 60, "release", 1_000_000, 900_000),
              ev(5_000, "control", 60, "start"),
              ev(950_000, "control", 60, "finish")]
    r = analyze(events)
    assert r["total_deadline_misses"] == 1 and r["verdict"] == "DEADLINE MISS"

def test_clean_trace_passes():
    events = []
    for i in range(10):
        rel = i * 1_000_000
        events += [ev(rel, "control", 60, "release", 1_000_000, 900_000),
                   ev(rel + 2_000, "control", 60, "start"),
                   ev(rel + 200_000, "control", 60, "finish")]
    r = analyze(events)
    assert r["verdict"] == "PASS" and r["total_jobs"] == 10
    assert r["threads"][0]["release_jitter_ns"]["max"] == 0

def test_priority_inversion_flagged():
    events = [ev(0, "control", 60, "release", 1_000_000, 900_000),
              ev(1_000, "logger", 10, "start"),
              ev(2_000, "logger", 10, "finish"),
              ev(3_000, "control", 60, "start"),
              ev(4_000, "control", 60, "finish")]
    r = analyze(events)
    assert r["priority_inversion_count"] >= 1

def test_sample_trace_roundtrip(tmp_path):
    out = tmp_path / "trace.csv"
    gen_sample(out, jobs=200)
    r = analyze(load_trace(out))
    assert r["total_jobs"] > 200
    assert r["total_deadline_misses"] >= 1  # seeded logger blocking
    assert {t["thread"] for t in r["threads"]} == {"control", "sensor", "logger"}

def test_histogram():
    assert "#" in histogram([1, 2, 3, 100])
