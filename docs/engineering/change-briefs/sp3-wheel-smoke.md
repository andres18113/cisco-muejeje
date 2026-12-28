# Verify the installed distribution before delivery

Risk L, base `304ce1b58d35e1336567ac6d382c2b82264ddd45`. Extend the
existing Linux checks job. This change excludes publishing, version or
dependency changes, Packet Tracer, extension packaging and new jobs.

## Specs

1. Install the built wheel into a fresh environment outside the repository
   over only the locked runtime dependencies. A workflow test requires the
   build before this installation, without an editable project or extras.
2. Require both help entry points and a valid two-router DHCP plan with
   eight devices and seven links, as in the namespace migration. Verify the
   installed package origin and advertised version. Refuse the checkout's
   editable import. Run the smoke test with the installed interpreter in
   isolation without starting a server.
3. Preserve the ordinary matrix, lock, type scope and coverage. Recheck the
   workflow tests and local wheel. A passing check confers no release,
   extension or LIVE qualification.

## Tasks

- Cover the existing CI omission and the editable false positive (1, 2).
- Add the isolated check and verify a newly built wheel (1–3).

## Log

The mission asks for reproducible delivery evidence. The previous checks
built a wheel and checked metadata from the editable installation. The
namespace migration recorded a separate smoke check at 31772fe. A clean
installation is needed to detect omissions from newer wheels.

At the base, the existing policy tests passed but the added workflow test
found no post-build wheel installation. The new editable refusal test also
required an explicit failure, so a missing script cannot satisfy it. All
four controls passed after the change. Replayed the workflow step offline
on Linux with Python 3.12.3 in place of the hosted 3.13 interpreter.
The locked runtime installed 36 distributions, then the project wheel
alone. Dependency consistency, both help commands and the plan passed.
The wheel SHA-256 was identical across three local builds. This neither
establishes hosted results nor pins the isolated build backend's transitive
requirements. The owner retains the release decision.
