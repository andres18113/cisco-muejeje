# SP-3 native entry and Java endpoint

High risk on `feature/server-pt-sp3-mail` from clean
`556934ecc214235c16ac3ecd41a2e1ee76bf5812`. The maintainer authorized
both routes. [Initial scope](server-pt-sp3-discovery.md) and its
measurements remain immutable. No product capability changes.

## First measurements

Windows Packet Tracer 9.0.1.0858, authenticated HTTP lifecycle. Both
private sessions used the commit above, tree
`9f7fcb2f19c31476621cb8279c54dd42d4be8281`. Local manifests cover
the entire original directories including the launch and release records.
Process records stay private. Times below are minutes from opening through
the closing census, rounded separately by phase.

| Scope | Launch | Setup | Observation | Restoration | Retirement and closing | Total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| SP3-DISCOVERY-01 | 0.42 | 0.33 | 0.35 | 0.20 | 0.50 | 1.80 |
| SP3-JAVA-01 | 0.33 | 0.22 | 0.06 | 0.15 | 0.65 | 1.41 |

**SP3-DISCOVERY-01** recorded FAILED. The blank fixture contained SP3A
and SP3B. The first `getDialog` for SP3B returned no object. No visibility
change or tree traversal followed. Three attributed readings saw only
the document and log. Device removal and two empty readings were VERIFIED.
The helper exited. A single close was sent. The main process disappeared
during the ownership check. The same progress-bar child recorded at
launch remained in the closing census. Later Windows process count was
zero. That later reading cannot establish the original exit time.

**SP3-JAVA-01** recorded INCONCLUSIVE. The guard returned
`GUARD_UNKNOWN` before Java started. SDK connection was BLOCKED.
Retirement, empty mailbox, lock release and zero processes were VERIFIED.
No SDK session or listener was created by this probe.

| Local manifest under `data/services/sp3-tools/` | Files | SHA-256 of manifest |
| --- | ---: | --- |
| `sp3-discovery-01.sha256` | 30 | `0f12f08681aa631b02c047bb14e0ae53f18bc6c28bb9f41d34ef977760ba746c` |
| `sp3-java-01.sha256` | 26 | `cc0d9565e5b2c011b998fd4de7cfaf6753e4f82665fedc3fbda904568003c546` |

## Follow-up rules

1. **SP3-DISCOVERY-02** measures whether a safe entry to the Workspace
   List exists on the owned document. Same isolated two-PC fixture.
   Only structural checks and in-memory comparisons to fixed public
   menu labels or accelerator metadata. Require foreground, exact PID,
   creation, path, document and log, known non-password controls and
   bounded traversal. No user values, raw UI text, clipboard, clicks,
   simulated keys, invocation, focus changes or UI subscriptions.
   Count only unambiguous actionable candidates. Refuse any ambiguity,
   unexpected foreground, cancellation, late or malformed observation.
   A candidate cannot prove activation, window identity or mail retrieval.
2. **SP3-JAVA-02** measures why the previous guard stopped. Use a
   separate blank session. Check the documented listening port in
   existing authenticated HTTP and the fixed Windows endpoint independently.
   Persist finite stage codes only. Require agreement on port 39000,
   enabled document, original process and no unrelated peer before the
   one SDK attempt. Keep the peer, read and release checks of SP3-JAVA-01.
   No other port, external host, registration, preferences, UI interaction
   or subscription. Distinguish no listener, a refused connection,
   unreadable state and an unconfirmed close.
3. Both follow the initial isolation, evidence and review rules. One fresh
   reservation each, on an idle host, sequentially. Expect 4–10 minutes
   each, 900 seconds maximum, 180 seconds for observation and 240 seconds
   reserved for cleanup. Never spend the A1 allocation. No message, account
   or secret access. Require two restored observations and normal close.
   Stop after a second FAILED run and report options.
4. Replay the retirement race on the original operator. After one close,
   if the parent has disappeared during the guard, permit only the existing
   bounded read-only wait when the census is empty or every remaining row
   exactly matches a complete owned helper seen before close. Reject a
   changed child, foreign process, reused PID, present parent, unreadable
   census, mailbox activity or changed claim. Require final zero and no
   additional input. Test ambiguous release independently of observation.

## Evidence behind the choices

Installed Cisco help, relative to `help/default`. See
`AccessibilityBasics.htm` lines 112–115 for the Devices table Name cell
and Enter. See `keyboardShortcuts.htm` lines 758–760 for Shift+W in Logical
Workspace, and `workspacelist.htm` lines 22–33 for editable coordinates.
`IpcAPI/class_dialog_manager.html` lines 100–121 describe existing dialogs.
No documented named opener was found in the 376 IPC class pages examined.

`ipc.htm` line 43 describes a configurable default and optional listening.
`IpcAPI/class_i_p_c.html` line 109 and `class_ipc_manager.html` line 159
document the port getter. An offline public-signature scan with JDK 17
`javap` over 2,047 classes in `com.cisco.pt.ipc` of Cisco SDK 9.0.0.0
found client UUIDs and typed client events. The mail event carries
sender, subject, time and body. It lacks independent recipient and
unique message identity. The mailbox accessor repeats the previous
incomplete observation. No independently confirmed in-session release
or exact PC receipt follows. Both remain UNOBSERVABLE.
