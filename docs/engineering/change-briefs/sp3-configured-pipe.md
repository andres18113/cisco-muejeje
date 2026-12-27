# Supervise the configured private Qt helper

Risk L. Base d412709 on feature/server-pt-sp3-mail. A2-32 reported only
an unknown helper result after context identity succeeded. There is no
evidence about its failure phase, no observed Save or Receive reservation
and no permission to repeat its work. Preserve the original outcome.

## Specs

1. Separate inventory inspection from interaction. Bind a fresh closed
   profile to one process incarnation, one non-input desktop, two owned
   window handles and a cancellation signal. Check inventory and restoration
   before any SMTP attempt. The helper receives only fixed parameters and
   the expected synthetic sender and subject, never account credentials.
2. A fresh positive independent decision must precede the first UI action.
   Inspection permits only the matching list query. A visit requires
   authorization, recipient IPC, Save, pre-Receive and fetched observations,
   in order, each once. Refuse stale, mistyped, malformed, duplicate and
   late replies. A negative result cannot authorize the next effect.
3. Distinguish real EOF from an empty line. Bound lines, messages, runtime
   and shutdown. A failed, interrupted, late or ambiguous handoff preserves
   custody. Retain the last trusted phase without process output or error
   text. A clean exit and complete protocol remain necessary but insufficient
   for client verification. Recheck IPC, tab, account and process separately.
4. No new public surface, catalog entries or ordinary UI entry points. Keep
   the empty fixture unchanged. Never switch desktops, use global input,
   start another lab, or retry an uncertain UI action.

## Tasks

- Exercise generated protocol substitutions at every phase and the real
  private pipes against a synthetic child. Include explicit denial, late
  responses, worker failure and incomplete cleanup.
- Implement bounded handoff and source-controlled command selection.
- Verify the integrated profile and review it before any fresh experiment.

## Log

The prior private launcher used a six-line cap and distinguished EOF by
truthiness. The configured worker adds a profile challenge and the longest
valid exchange now needs six lines followed by a separate EOF observation.
An explicit check is necessary even for the inventory-only path.

The missing worker caused collection failure on the base. All 127
substitutions and synthetic worker cases then passed on Linux, including
an overlong response, a blank line in place of EOF, unexpected termination,
late replies and missing or incorrect permissions. The synthetic child
verified that bridge tokens and unrelated environment variables were absent.
Windows, the configured PowerShell decoder and all real effects are separate
checks. A handoff does not release the session or the desktop.
