# QNX JitterScope

A host-side timing analyzer for **QNX SDP 8.0 (QNX Everywhere)** — category:
**Developer Tooling & Host Tools**, QNX Global Hackathon.

QNX guarantees *when* code runs. JitterScope checks whether your threads
actually kept that promise: feed it a timestamped trace from a QNX 8.0 target
(QEMU x86_64 / aarch64le, Raspberry Pi 5, or any supported board) and it
reports, per thread:

- response time (release → finish): min / mean / p99 / max
- execution time (start → finish) and release jitter vs. the nominal period
- deadline misses and miss rate, with a CI gate (`--fail-on-miss`, exit 2)
- priority-inversion risk windows: a higher-priority job pending while a
  lower-priority thread runs
- an ASCII response-time histogram for the worst thread
- text or JSON output (stdlib-only Python 3.10+, runs on Linux/macOS/Windows)

## Quick start (host, no SDP needed)

```sh
python3 -m jitterscope.cli gen-sample trace.csv
python3 -m jitterscope.cli analyze trace.csv
python3 -m jitterscope.cli analyze trace.csv --json
python3 -m jitterscope.cli doctor
```

The sample trace models a 1 ms control loop (priority 60, 900 µs deadline),
a 5 ms sensor task (priority 40) and a best-effort logger (priority 10) that
periodically blocks the control loop — the analyzer flags the resulting
deadline misses and inversion windows.

## On a real QNX 8.0 target

`target/jitterscope_sampler.c` is a QNX 8.0 program: a `SCHED_FIFO` periodic
thread timestamped with `ClockTime(CLOCK_MONOTONIC)`, logging deadline misses
through `slog2`, printing CSV in exactly the format the host tool consumes.

- QNX version: **QNX SDP 8.0** (free via QNX Everywhere, non-commercial)
- Targets: **QEMU x86_64**, **QEMU aarch64le**, Raspberry Pi 5
- Toolchain: `qcc` (GCC 12.2, `gcc_ntox86_64` / `gcc_ntoaarch64le`)

```sh
source ~/qnx800/qnxsdp-env.sh        # sets QNX_HOST / QNX_TARGET
qcc -Vgcc_ntox86_64 -O2 -Wall -o jitterscope_sampler target/jitterscope_sampler.c
# copy to the QEMU target, run, capture, analyze on the host:
./jitterscope_sampler 200 > trace.csv
python3 -m jitterscope.cli analyze trace.csv --fail-on-miss
```

## Trace format

CSV or JSON lines, one event per row:

```
ts_ns,thread,priority,event,period_ns,deadline_ns
0,control,60,release,1000000,900000
5000,control,60,start,0,0
210000,control,60,finish,0,0
```

`event` ∈ `release, start, finish, block, unblock, pulse, msg_send, msg_recv`.
Timestamps are nanoseconds from a monotonic clock.

## Tests

```sh
python3 -m pytest tests/ -q
```

## Evidence of QNX use

- `target/jitterscope_sampler.c` uses QNX-specific APIs: `ClockTime()`
  (`<sys/neutrino.h>`), `slog2_register`/`slog2f` (`<sys/slog2.h>`),
  `SCHED_FIFO` priorities in the QNX priority model, built with the SDP 8.0
  `qcc` toolchain for `gcc_ntox86_64` / `gcc_ntoaarch64le`.
- The host tool's whole purpose is analyzing software targeting QNX 8.0:
  period/deadline/jitter budgets, priority-inversion windows, and a CI gate
  for QNX timing regressions.

## License

MIT — see `LICENSE`.
