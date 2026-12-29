# Check every new product module introduced after cdd007d

Risk L, delivery control at `304ce1b58d35e1336567ac6d382c2b82264ddd45`.
Only the configured mypy file set changes. Keep the implementation,
dependency lock, runtime, namespaces, public tools and LIVE behavior intact.

## Specs

1. Preserve the original 23 files and check the other 11 new modules added
   under the production package between cdd007d and the base. Verify all 17
   additions by comparing Git paths with the configured set.
2. Detect a synthetic incompatible assignment in every added path, then
   run unmodified sources with no extra suppressions or exclusions. Use
   temporary mypy shadow files, never change production for this control.
3. Keep the existing local and hosted command. Measure the checked scope
   and distinguish cross-target diagnostics from native execution.

## Tasks

- Check omissions, fault detection and the original source set (1–2).
- Extend only the named boundary and verify it against locked dependencies (1–3).

## Log

The 23-file check passed on the base. Only six of the 17 new files were
in scope. The remaining 11 passed an explicit check, as did all 34 together.

With the 23-file configuration, shadowing all 11 omitted modules with
one incompatible assignment each still passed. The expanded command
reported 11 assignment errors in exactly those 11 files. The unmodified
34-file check then passed, as did diagnostics targeting Python 3.13 and
win32 from Linux. A separate Python 3.11 target on this 3.12 installation
failed parsing a 3.12-only rpds stub with both the original and extended
scope. The hosted type job uses Python 3.13. No native matrix leg or
repository-wide typing claim follows from these checks.

### New DHCP evidence module

Risk L for the delivery control at `42159e9c`. The extraction in
`a950c09d` created an eighteenth module since `cdd007d`. Keep the same
type-check command on both systems. Require all 18 production additions
in the explicit list. Use a temporary shadow with an invalid assignment
to prove that the new module is checked. Require the complete unchanged
suite of types to pass with the checked-in lock. No runtime change, new
suppression, dependency change or extension of DHCP capability is in scope.

Including the pure decoder in the check exposed six existing diagnostics
on context values, the MAC, numeric lease time and the first end index.
Risk remains L. Refine local types with explicit checks and a small
identity validator. Preserve exact numeric acceptance, raw fields and
fault precedence. Verify a generated matrix on both sides, including
booleans, malformed inputs and finite offsets. No changes to public
signatures, commands, certainty or acceptance criteria.

The previous 34-file check missed a deliberate incompatible assignment
to the new module. Checking 35 caught that assignment and the six
pre-existing gaps. The corrected decoder and all 35 files passed mypy
both on Linux and with Python 3.13 and win32 as checker targets. The
shadow then produced exactly the single intended error. All 18 new
production files are covered. The diagnostic with a win32 target does
not run Windows. The lock check and 267 focused tests passed, including
11 new numeric cases also passing on the predecessor. The same 7,168
generated scans produced identical output and replay results.

### SP-5 extension after the architecture review

Risk L. Preserve the 35 configured sources and check the new production
modules since the SP-3 merge `9226942b`. Include all MCP handlers, the
reader ports, recorded observations and both distribution checks. Keep the
locked dependencies, platform, command and existing diagnostics policy.
Test that each addition detects an incompatible assignment in a temporary
shadow file. Run the unmodified sources and the exact delivery suite.

The first explicit check of 90 paths exposed four errors in process
retirement timestamps. Preserve exact integer or float checks, rejection
of booleans, ordering, finiteness and the first terminal zero. Checking
the broader directories and scripts exposed 17 more diagnostics. Require
the exact named capability, typed SDK text resources, independent feature
lists, canonical URL validation and an actual request before reading a
mail identity. Recheck the existing host and negative identity matrix,
both tool surfaces and the installed-wheel workflow. No new server, scope,
credentials, status or LIVE permission.

Include both qualification coordinators, the runtime facade, the service
entry point and the configuration, deployment and discovery records. A
broader probe found two model inference errors and ten service errors.
Keep optional observation capabilities outside the mandatory port. Preserve
the existing availability checks and allow only a real optional read.
Check the action and verification row types together and admit the two
documented capability record kinds to the read-only service mapping.
Compare the admission records, journal and batch order with SP-3.

Checking the service applicator itself surfaced a mixed-family lease
comparison. An IPv6 exclusion endpoint can raise during a routed IPv4
admission, or escape the comparison through short-circuit evaluation.
Parse the full IPv4 policy before comparing any addresses. Reject an
unreadable policy without binding the client. Keep the concrete expectation
type across dependency ordering, including its rank callback, and keep
capability readiness distinct from the per-request observation.

The win32 target found three host-only POSIX operations in the larger
scope. The public live entry already requires Linux on WSL. Refuse a
direct native host before creating its store or witness, and refuse the
POSIX history reader before a file open. Preserve the Windows worker and
the Linux safety flags. Verify both refusals, the independent witness,
and the complete type set with a win32 checker target.

Check the service session that connects the guarded transport to DHCP
observation. Consumers read the four dispatch facts from immutable bridge
results. Declare these as read-only properties on the port and check the
actual wiring on both type targets.

### SP-5 observations

The configured check passed on 199 files, including the configuration
applicator and all 105 production Python additions since the merge.
For each of the 164 additional checked files, a temporary mypy shadow
added an incompatible string assignment to an integer variable. The
same command reported exactly 164 assignment errors in those 164 files,
with the expected source paths and line numbers. No shadow was installed.
The clean set also passed with a Python 3.13 win32 checker target.
This is a type check. Native installations are checked separately.
