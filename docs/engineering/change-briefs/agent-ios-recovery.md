# First-party IOS recovery and integration

Risk L. Start b89ffc3 on feature/first-party-pts in cisco-muejeje-pts,
base cisco/main 3656667. Target Windows Packet Tracer 9.0.1.0858.
Only the approved disposable CM-LAB session and matching dialogs are in scope.
Keep V5 registered and stopped in that instance. Leave other labs, credentials,
permissions and sealed records untouched. No publication.

## Specs

1. Reproduce independent terminal states from the prior native trial.
   Recover autonomous typed IOS on session-owned fresh devices. Validate
   roles, ports, input, prompts, mode transitions and results. Refuse foreign
   ownership, pending input, authentication, pager and ambiguous results.
   Generate failure cases at each command. Never replay a possible effect.
2. Verify W1–W9 on the optimized public driver with controlled installation,
   exact build and separate readback. Record refusals, timing and cleanup.
3. Integrate first-party operation through Cisco-MCP without a V5 fallback.
   Test startup, isolation, and compatibility against accepted workloads.
4. Track CP-LIVE, CP-SCALE, voice, printers and Server-PT by actual evidence.
   Retain the deployment brief's version gates. Require measured parity,
   recovery and independent installation before default replacement.

## Tasks

| Task | Specs | Commit |
| --- | --- | --- |
| 1.1.0 terminal recovery, qualification and cleanup | 1, 2 | Pending |
| 1.2.0 opt-in integration and workload regressions | 3, 4 | Pending |
| 2.0.0 replacement decision | 1–4 | Pending |

## Log

The operator requested stable autonomous enterprise configuration. The previous
candidate demanded simultaneous privileged prompts on two lines and refused
both native targets. Compare supported Cisco interfaces and the legacy host
path, keeping legacy code and artifacts out of the agent.

The legacy Python driver uses Device.getCommandLine and separate reads.
Its configureIosDevice implementation is absent. The installed CiscoDevice
reference documents separate IPC and console accessors and enterCommand with
an explicit starting mode. The approved IPC recovery uses that mode only
on an owned device with empty enable credentials, no pending input and an
individual native confirmation. It never answers a login or setup dialog.

Initial regression failed on b89ffc3. Independent review reproduced a pager
behind syslog, mode drift and status zero with authentication prompts.
Extended the fault cases and refreshed the IPC line between commands.
Only fixed queries enter the command path. Command acceptance must remain
separate from observed state or traffic.
