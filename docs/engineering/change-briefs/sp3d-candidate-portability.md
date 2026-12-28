# SP-3D portability of the offline qualification controls

Risk L inherited from the SP-3 delivery gate. Base e4a494c on
feature/server-pt-sp3-mail. Restrict this step to the tests and their
interpretation. Keep the public registration and production storage intact.

## Specs

1. Compare every SDK tool in registration order against the prior surface,
   including all input and output schema fields. Remove only shared docstring
   indentation and surrounding blank lines using Python's cleandoc. Preserve
   missing descriptions, significant content, internal lines and indentation.
2. Keep one real, isolated deployment and run store per DHCP control, within
   a short pytest root on Windows. Exercise the same four refusal reasons.

## Tasks

- Check the raw descriptors on both locked interpreters, then recompute the
  canonical reference from the Linux rows matching the cdd007d digests.
- Test different docstring indentation, wording, order and schema changes.
  Shorten the temporary roots. Re-run the full affected selection on each OS.

## Log

Linux on 3.12.3 passed 2,546 tests with four skips. Windows on 3.13.17
passed 2,543 tests with one skip and failed six. All four DHCP failures
preceded admission in os.replace while publishing a temporary manifest in
the long pytest directory. Both real SDK profiles changed raw fingerprint.
For the 65-tool profile the only different field was the indentation of
63 descriptions. Both profiles yielded identical digests across the two
OSes after cleandoc. The raw Linux digests matched the committed baseline.
No LIVE evidence is implied by these offline results.

## Windows manifest controls on 28 December

Risk L for the same qualification controls. On `79f597b` Windows
reported 112 failures and 102 setup errors across 13 modules under a
temporary root in the Windows Temp directory. The same modules under
a short private pytest root gave 607 passes and three failures. Two
end-to-end commissioning controls still failed while publishing the
manifest. The third failure concerns an ambiguous cold HTTP read and
is tracked in the [access brief](sp3c-access-forwarding-window.md).

Keep the production store, checkout subdirectory, full fixture, manifest
identity, clients and assertions unchanged. Give only those two tests
fresh short names from pytest's temporary directory factory. Verify the
same controls and the full suite using an unused short base on Windows.
Document the pytest base selection and its deletion behavior. This does
not establish support for long production paths.

Use the runner's temporary directory for a fresh compact pytest base in
the Windows CI leg. Test that the path is unique, checked for collisions
before pytest can remove it and supplied to the full parallel command.
Keep triggers, matrix, dependencies and coverage unchanged. The local
failure establishes the path sensitivity. Hosted execution is separate.
