# Offline bridge isolation

Risk L, base `5a3879be5dc1d5ac0c4866610def8c30a40ab41d`, clean independent
integration checkout. Scope is the test harness and test doubles. No changes
to product HTTP, FILE, token policy, runtime authority, held recovery or LIVE
evidence. A transient non-free port coincided with the Windows 3.13 suite.
The timing alone cannot identify an owner.

## Specs

1. Offline capability tests exercise the real selection gate, including
   failed bootstrap, without attempting to listen or call the configured
   operator bridge. Detect both outbound connections and binds independently
   of the reported readiness result. Exercise the entire suite under the
   same check and close any other demonstrated routes.
2. Keep real ephemeral loopback, HTTP privacy, token and refusal tests. Keep
   FILE and token state disposable before collection. No pytest hash of the
   operator's token. Prove this with a synthetic inherited profile, and keep
   the repository, explicit protected paths and the redirected token under
   change detection.
3. Check both hosts with synthetic state and independent listener observations.
   Preserve the exact original E9-43 record. Never infer an IPC command, a
   release, or the identity of an earlier process from an offline result.

## Tasks

- Reproduce the accidental port and profile accesses (1, 2, `a23f2b3c`).
- Isolate the underlying paths and check positive controls (1, 2, `a23f2b3c`).
- Verify complete suite and native observations (3, `a23f2b3c`).

## Log

The initial static trace showed that the capability fixture still asked the
real registry for a signed ping before calling its fake selection. Empty
selection also requested the real bootstrap. The suite's original integrity
check captured the inherited profile token before installing temporary
state, even with an environment token set. Use only synthetic profiles for
fault injection. The current campaign remains held during these checks.

### Faults and corrected fixtures

With a synthetic inherited profile, a child failed when the original
sentinel opened its token. With socket calls refused, seven ping cases
and four capability cases failed. Refusing only the registry's HTTP
client still left one real bind attempt in the unavailable-transport
case. The fixtures now refuse HTTP and bridge construction before either
can open a socket. Each fixture fails if it reaches a socket operation.
The capability case requires `BRIDGE_START_FAILED`. The regular preflight,
real ephemeral HTTP and explicit protected-path tests remain active.

A provisional Linux 3.12 run used a process audit hook for socket binds
and connects on 54321. It recorded 11 cases with attempted connections
and one of them with an attempted bind. After the correction, the same
audit recorded none across 13,203 passes and 45 skips. The test profile
also detected a deliberate write to the redirected token. The 115
focused checks passed.

Before starting the separate Windows 3.13 suite, a passive observer
identified an outgoing loopback `SYN_SENT` from the existing Packet Tracer
Qt helper. A broad connection monitor failed its all-quiet criterion
with activity in 803 of 805 samples and no listener in any sample.
A second observer checked listeners and connections outside `SYN_SENT`.
All 755 samples were clear. Sampling cannot establish which process
owned a past listener or rule out activity between samples.

### Independent full runs

Candidate `a23f2b3c61d961a69f99df1b3f8e538429a4ac6c`, tree
`4add3bcc57239a1040846683aab83e9cc4d99dc0`, used four separate
locked checkouts and runtimes outside their source trees. Each passed
the exact clean delivery gate against `3656667f` with 233 Python files.
The four JUnit reports contained the same 13,248 case identities.

| Host | Python | Passed | Skipped | Failures |
| --- | --- | ---: | ---: | ---: |
| Linux | 3.11.18 | 13,203 | 45 | 0 |
| Linux | 3.13.18 | 13,203 | 45 | 0 |
| Windows | 3.11.18 | 13,211 | 37 | 0 |
| Windows | 3.13.17 | 13,211 | 37 | 0 |

Both Linux coverage runs included branches and reported 86% overall.
The Linux 3.13 type check covered 35 modules. MkDocs, wheel build,
isolated installation and both entry points passed. The Windows 3.11
monitor sampled 833 times with no listener and no connection outside
the outgoing SYN state. Pytest emitted deprecation warnings about an
iterator used for parametrization and class-scoped fixture methods.

All four reports skipped 23 cases in common. Eighteen passed separately
on this source with the original sealed files. The two opt-in Windows
Forms controls passed later at `2de1fc13`. See the
[regression comparison](sp3d-regressions.md#positive-receipt-and-isolation-controls).
Three historical checks still lack their raw inputs. Those are the D-DHCP
readings, a retained positive voice run and the pool-command qualification
artifact. Their exact recorded names were absent from the maintainer
checkout, both sibling extension checkouts, the clean Linux supervisor
and the native Windows lab. No replacement files were synthesized.
None of these results establishes a new Packet Tracer service outcome.
