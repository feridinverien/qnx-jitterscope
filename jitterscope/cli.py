"""CLI: qnx-jitterscope analyze|gen-sample|doctor"""
from __future__ import annotations
import argparse, json, os, random, shutil, sys
from pathlib import Path
from .core import load_trace, analyze, render_text

def gen_sample(path: Path, jobs: int = 200, seed: int = 8) -> None:
    """Deterministic synthetic QNX-like trace: a 1 ms control loop (prio 60),
    a 5 ms sensor task (prio 40) and a best-effort logger (prio 10).
    A few control jobs miss their 900 us deadline when the logger holds a
    resource, so the report has something real to flag."""
    rng = random.Random(seed)
    rows = []
    for i in range(jobs):
        rel = i * 1_000_000 + rng.randint(-15_000, 15_000)
        exec_ns = rng.randint(180_000, 320_000)
        if i % 37 == 20:  # logger blocks the control loop: deadline miss
            exec_ns = rng.randint(950_000, 1_150_000)
        rows += [(rel, "control", 60, "release", 1_000_000, 900_000),
                 (rel + rng.randint(2_000, 9_000), "control", 60, "start", 0, 0),
                 (rel + exec_ns, "control", 60, "finish", 0, 0)]
    for i in range(jobs // 5):
        rel = i * 5_000_000 + rng.randint(-40_000, 40_000)
        rows += [(rel, "sensor", 40, "release", 5_000_000, 4_000_000),
                 (rel + 5_000, "sensor", 40, "start", 0, 0),
                 (rel + rng.randint(300_000, 700_000), "sensor", 40, "finish", 0, 0)]
    for i in range(jobs // 10):
        rel = i * 10_000_000
        rows += [(rel, "logger", 10, "release", 10_000_000, 0),
                 (rel + 3_000, "logger", 10, "start", 0, 0),
                 (rel + rng.randint(500_000, 1_400_000), "logger", 10, "finish", 0, 0)]
    rows.sort()
    with path.open("w", encoding="utf-8") as f:
        f.write("ts_ns,thread,priority,event,period_ns,deadline_ns\n")
        for r in rows:
            f.write(",".join(str(x) for x in r) + "\n")

def doctor() -> int:
    print("QNX JitterScope doctor (host tool for QNX SDP 8.0)")
    for var in ("QNX_HOST", "QNX_TARGET"):
        print(f"  {var}={os.environ.get(var, '(not set - source ~/qnx800/qnxsdp-env.sh)')}")
    for tool in ("qcc", "mkifs", "mkqnximage", "qemu-system-x86_64", "qemu-system-aarch64"):
        print(f"  {tool}: {shutil.which(tool) or 'not found'}")
    print("  Host analysis works without the SDP; target sampler needs qcc from QNX Everywhere.")
    return 0

def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="qnx-jitterscope",
        description="Timing/jitter/deadline analyzer for QNX SDP 8.0 traces (host tool).")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze", help="analyze a CSV/JSONL trace")
    a.add_argument("trace")
    a.add_argument("--json", action="store_true", help="emit JSON instead of text")
    a.add_argument("--fail-on-miss", action="store_true",
                   help="exit 2 when a deadline miss or inversion risk is found (CI gate)")
    g = sub.add_parser("gen-sample", help="write a deterministic sample trace")
    g.add_argument("out")
    g.add_argument("--jobs", type=int, default=200)
    sub.add_parser("doctor", help="report host QNX SDP/QEMU availability")
    args = p.parse_args(argv)
    if args.cmd == "doctor":
        return doctor()
    if args.cmd == "gen-sample":
        gen_sample(Path(args.out), jobs=args.jobs)
        print(f"wrote {args.out}")
        return 0
    events = load_trace(args.trace)
    report = analyze(events)
    print(json.dumps(report, indent=2) if args.json else render_text(report, events), end="" if not args.json else "\n")
    if args.fail_on_miss and report["verdict"] != "PASS":
        return 2
    return 0

if __name__ == "__main__":
    sys.exit(main())
