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
