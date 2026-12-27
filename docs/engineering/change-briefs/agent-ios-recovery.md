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
On 69b3ccb the controller verified empty inventory and two new devices.
Read-only ios.state failed before configuration. The controller ended with
both devices still in the disposable workspace. After stopping and removing
the agent, a separate on-demand inspector measured the IPC mode as logout,
empty input and empty prompt, matching owner and no getOutput function.
Both devices had finished booting and had empty enable credentials. The
2911 console was at setup. The 2960 console was logged out. Removed the
inspector and discarded the unsaved lab. Reproduced the missing accessor
in the harness. Use the documented command result for IPC output.

### Running the integrated controller

Use the checkout's installed `pt-mcp` command or its Python module equivalent.
Configure the MCP client for stdio with a separate process for each fresh
session. The controller reads `LOCALAPPDATA` from its environment. Under WSL
set it to the absolute Linux mount path of the Windows user's local app data.

```text
pt-mcp agent --manifest dist/ios/manifest.json
python -m packet_tracer_mcp agent --manifest dist/ios/manifest.json
```

Select one command. The default agent surface provides device and template
catalogs, model details, plan estimation, generation, validation, automatic
plan repair and explanation alongside inventory, status and settlement. These
eight planning tools operate offline and retain their existing MCP schemas.
Plan repair changes only the returned plan. Start with `pt_list_devices`,
`pt_list_templates`, `pt_get_device_details`, `pt_plan_topology` and
`pt_validate_plan`. Planning success grants no deployment authority.

For an authorized disposable lab follow the controlled installation procedure
in `EXTENSION/agent/README.md`. Supply all of these additional arguments at
startup with paths and digests obtained from the selected installation.

```text
--operations --artifact <absolute-pts-path> --artifact-sha256 <independent-sha256> --registered-source <absolute-editor-export> --session <fresh-32-hex-session>
```

Registration exposes the typed operations. It does not prove a live session
or validate the artifact bytes. Per-mutation checks still enforce the
installation, process and session bindings. Use `pt_agent_status` to inspect
the selected session. A pending operation must be settled before another
request. Never restart a controller to replay an uncertain mutation.

The explicit agent route has no raw execution, HTTP bridge, automatic plan
deployment or enterprise reference orchestration. `pt-mcp` without the agent
subcommand continues to select the original enterprise server. The standalone
`python -m packet_tracer_mcp.agent_server` retains its narrower agent surface.

### Baseline evidence

The original console and module entry paths failed all three new integration
tests. AST comparison at b89ffc3 confirmed identical function bodies for
all 64 named handlers, with eight moved into the shared offline adapter.

Independent review reproduced a foreign-session handshake and false MATCH for
missing or duplicate ports. Added pre-claim session pinning and checked port
existence and multiplicity on both ends. Regression coverage includes all
eight CP-LIVE projections, 314 devices, 219 cable pairs, 132 endpoint targets,
69 phones and eight printers in the final synthetic CP-SCALE workload.
A separate Server-PT fixture covers listener flags. No native traffic claim.

The first trial process 43244 raised a Cisco crash dialog after exit. Its
local dump reports an execute access violation outside the loaded module
ranges. A previous dump for 40696 has the same broad classification. The
metadata does not establish a common fault or an agent cause. No dumps or
application logs are included in the release kit.

On 4b61759, a clean 2911 and 2960-24TT reported the expected idle IPC
state. The first command returned an object with first equal to zero and a
string second. The 2911 entered (config-if)#, with native mode intG. The
operation remains UNKNOWN. A separate read-only inspector after controlled
shutdown observed 0.0.0.0. No replay. Discarded the unsaved workspace after
removing both test registrations. The process raised an exit crash again.
The second local dump also shows an execute access violation outside listed
modules. Test the matching port family and refuse mismatches.

### W9 discarded laboratory disposition

Extend spec 2 for a confirmed discarded disposable lab. Preserve every
original file, retain UNKNOWN and forbid replay. Permit future work only
with an explicit operator disposition bound to a stopped engine, exact
terminal UNKNOWN receipt, known installation pin, and later successful
ownership observation of the same CM-LAB target. Reject outstanding inputs,
malformed evidence, substitutions, other labs and unconfirmed disposal.
This assertion about disposal cannot prove an effect absent or repair a
production topology. Test tampering and omissions before recording a decision.

### Native sequence regression and independent port checks

Start bc20c4a, risk L. The first successful four-device trial exposed a stale
IPC prompt after setHostName. Reproduce it in the existing Node harness.
Use typed hostname input with the documented global command path and end.
Require current ownership, empty input, matching new hostname and exact modes
at both transitions. A failure after entry stays uncertain. Test another IOS
action on the same device immediately after rename. Add automatic same-session
readback for router address and administrative switch access/trunk settings.
Leave operational state and forwarding to separate queries.

### Integration regression and controlled qualification

At 365bba2 extend the CP-LIVE checks through a real stdio client and a
temporary mailbox using the existing synthetic Cisco network fixture.
Require plan binding before publication, exact receipt order, a final
four-target page after the first 128 and detection of one wrong gateway
on that last page. The unchanged empty network control failed all three
cases. Also cover the observed split between console and no-history IPC
lines on a renamed device. These are offline guards for specs 3 and 4.
