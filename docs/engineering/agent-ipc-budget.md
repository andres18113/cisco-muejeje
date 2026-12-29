# Agent IPC budget for CP-SCALE

This offline benchmark counts JavaScript method calls into synthetic IPC
objects. One API call need not equal one native message. The counts do not
measure latency, simulator work, device support or successful deployment.
See [read performance](agent-performance.md) for a separate timing study.

## Reproduce

Use a clean checkout with Node on PATH and the locked test dependencies.
Run from the repository root. On Linux the following commands restrict the
measurement to one logical CPU.

```bash
set -e
uv sync --locked --extra test
out=$(mktemp -d)
taskset -c 0 .venv/bin/python -m tests.benchmark_agent_ipc > "$out/budget.json"
taskset -c 0 .venv/bin/python -m pytest -q tests/test_benchmark_agent_ipc.py
```

The JSON records the assembled build, source and fixture digests. Each of
the 16 runs identifies the initial ledger, operation, order and negative
control. Each entry in `steps` gives the operation, total and individual
method counts. Identically named methods on different object types share a
counter. An assertion failure invalidates the run.

## Reference counts

The source at `78c123cf` produced the following totals on Node 24.24.0.
The first two measurement columns are single reads before a mutation.
The other columns include all five operations per change. Reversed runs
invert device enumeration, cable enumeration and the two ends of every cable.

| Devices / links | Lab read | Topology read | Create | Connect | Create reversed | Connect reversed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 4 / 4 | 269 | 89 | 1610 | 1718 | 1670 | 1784 |
| 32 / 32 | 1921 | 649 | 11158 | 11098 | 11638 | 11584 |
| 132 / 96 | 6201 | 2181 | 36222 | 35562 | 37662 | 37008 |
| 314 / 219 | 14284 | 5054 | 83475 | 81723 | 86760 | 85014 |

The five operations follow the controller's `lab_change` order. They are
`lab.observe`, `topology.observe`, one mutation and the same two fresh
reads. The harness executes the assembled handlers directly. It excludes
setup, transport, confirmation dialogs, protocol receipts and Python checks.
The mutation adds and renames a PC or connects Router3 FastEthernet0/1 to
Switch10 FastEthernet0/24. Each case starts from a fresh simulated ledger.

Five ownership checks occur across the five calls. Each lab read checks once.
The mutation checks its initial state, rechecks before entry and verifies
the result. At 314 devices these checks account for 71,448 calls when creating
and 71,510 when connecting in normal order. A reference check uses
`33 + 14D + 45L + 3R` calls for D devices, L links and R reversed links.
A separate topology read uses `5 + 7D + 9L + 2P` for P plain ports.
These formulas describe this implementation and fixture only.

## Limits and controls

The four-device, 132-device and 314-device inventories come from
`ROUTER4_SWITCH10`, `FLOOR2` and `REMAINING`. The 32-device sample grows
the core by the first adjacent link in plan order within `FLOOR1` until 32
devices are selected, then includes all links between those devices. It is
a synthetic subset.

All fixtures are incomplete. They expose the occupied ports and two free
ports, with one extra port after PC creation. They omit IP getters, implicit
antennas, managed power objects and other unused ports. A synthetic creation
primitive seeds planned devices, including models outside stock admission.
The original primitive is restored before measurement. No Packet Tracer
instance or operational mailbox participates.

Each trial checks the complete expected inventory before and after the
change. A final untimed fault changes a serial or duplicates a device, port
or link UUID. The lab must refuse observation and stay quarantined. The
tests bound call counts separately from checking the ownership passes and
the exact simulated writes. No retry or cleanup follows the fault.
