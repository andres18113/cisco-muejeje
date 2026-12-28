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
