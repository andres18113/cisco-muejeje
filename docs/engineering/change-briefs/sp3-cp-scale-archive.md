# CP-SCALE archive storage

Base `cdd007d80fe22d3936a0528316f9f299944f10e7` with the
[deployment changes](sp3-deployment-ports.md) in the isolated
`feature/server-pt-sp3-mail` checkout. Risk L. This increment covers the
canonical archive boundary in the [architecture brief](sp3-architecture.md).
It excludes new LIVE actions, retry policy, lifecycle decisions, unrelated
readers and any modification of past evidence.

## Specs

1. Let the persistence adapter submit canonical bytes to an injected
   write-once port. Move archive filesystem effects out of the qualification use
   case, keep receipt imports compatible and shrink the import inventory.
   Verify the real persistence path and an in-memory recording port.
2. Preserve the existing JSON projection of typed reports and cleanup
   attestations, including the original run and phase, sanitized file name,
   UTF-8, sorted keys, indentation, final LF and SHA-256. Compare historical
   code on synthetic payloads. Check duplicate names and sanitized collisions.
3. Bind output to the governed root. Refuse redirected directories and
   redirected targets. Require exclusive creation and durable completion.
   On a failed or ambiguous write, withhold a receipt and never remove or
   rewrite the reserved path. Test failures before and after publication.
4. Preserve the distinct checkpoint, progress, pre-cleanup and cleanup
   paths. Check the coordinated failure path, archive history, cleanup
   and terminal reporting without contacting Packet Tracer.

## Tasks

- Introduce the archive port and relocate the exclusive writer (1–3, commit pending).
- Verify byte identity, containment and lifecycle outcomes (1–4, commit pending).

## Log

The request continues the deployment work through the archive store.
The prior implementation called the application qualification module to
create directories and write files from infrastructure. The only additional
direct caller was an archive test. The persistence adapter will keep its
existing CLI composition and accept a per-instance store for fault injection.
A directory symlink can redirect the configured archive root, and a short
write can otherwise return an unjustified receipt. Test those cases first.

The first run produced twelve failures and five passes. The old adapter
accepted a redirected directory and an in-tree alias. It could consume a
name before detecting invalid receipt metadata and create a directory before
discovering unserializable input. The new path validates before dispatch,
reserves the name by exclusive creation, flushes and synchronizes the file
and checks the byte count before returning a receipt. The receipt type
remains available through the qualification module. The standalone internal
writer and the test that calls it now use the persistence module.

Synthetic report, cleanup and mixed payloads matched the previous lengths
and SHA-256 digests. The cleanup test pins the historical digest on a fixed
portable input. The existing coordinator can ask for the same cleanup phase
again during finalization. A reserved name remains immutable even then, and
the failed run reports its observed cleanup without a successful publication.
This change gives the store no retry policy. No LIVE or historical artifact
was read as evidence of current operation.

Ruff required mechanical cleanup in the three existing modules involved in
the move. A syntax-tree comparison checked the retained qualification
functions, progress and checkpoint methods and existing test assertions.
The status and disposition enums retain their diagnostic display and JSON
values. The configured mypy scope and the port and persistence modules passed.
An additional mypy check of the qualification module found the same eighteen
pre-existing voice evidence typing errors before and after the move. The
focused archive, voice and import tests passed 43 cases.
The broader CP-LIVE, CP-SCALE and module-boundary regression passed 839 cases.
