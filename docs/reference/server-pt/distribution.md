# Install and verify the Server-PT distribution

Use this procedure to check a build of Cisco-Muejeje on Linux or Windows.
The package includes two MCP servers. Both can run over stdio without a
listener or a running simulator. The inherited version `0.8.0` identifies
many builds. Keep the Git commit and wheel SHA-256 with the results.

## Build and check one candidate

Start in a clean checkout of the intended commit with Python 3.11 or 3.13,
uv 0.13.15 on the path and a system temporary directory outside the checkout.
Use a fresh output directory. For a second system, copy the same wheel to
an empty directory and check it against a clean checkout of the same commit.
Git attributes keep packaged text and notices in LF format. If an older
checkout still has CRLF copies, use a fresh clone. Never edit the wheel to
match a working directory.

```sh
git status --porcelain
git rev-parse HEAD
uv build --wheel --out-dir dist
python -I scripts/check_wheel.py dist
```

The first command must print nothing. Skip the build step on the second
system. The last command requires exactly one wheel. It prints the digest
of the copy it will install. Compare it with the original digest and
require exit code zero and the final message
`Verified 0.8.0 installed enterprise and mail workflows over stdio`.
A digest alone does not establish that the installation passed.

The checker compares package files with the checkout, checks required
helpers, notices, entry points and dependency metadata, prepares a temporary
runtime from `uv.lock`, installs the wheel and checks dependencies. It runs
outside the checkout with disposable profiles and a synthetic token.
The two servers receive requests through the MCP SDK. No persistent user
configuration, operator approval or Packet Tracer project is needed.

## Install the checked file

Use a separate environment for the installed package. For example, from a
directory containing only the verified wheel, on Linux run

```sh
uv venv --python 3.13 ./runtime
uv pip install --python ./runtime/bin/python ./*.whl
uv pip check --python ./runtime/bin/python
./runtime/bin/pt-mcp --help
./runtime/bin/pt-mcp-mail --help
```

On Windows use PowerShell in the directory with the verified wheel.

```powershell
$wheel = @(Get-ChildItem -File -Filter *.whl)
if ($wheel.Count -ne 1) { throw "Expected one checked wheel" }
uv venv --python 3.13 ./runtime
uv pip install --python ./runtime/Scripts/python.exe $wheel[0].FullName
uv pip check --python ./runtime/Scripts/python.exe
./runtime/Scripts/pt-mcp.exe --help
./runtime/Scripts/pt-mcp-mail.exe --help
```

These commands resolve the wheel's runtime requirements. Use the checker
above for the exact dependency versions tested with the source tree.
Keep editable development and lab environments separate.

## Choose the MCP server

Configure the client with the absolute path to the corresponding installed
executable. Pass each argument separately. Use the default public surface.

| Command | What the distribution check exercises |
| --- | --- |
| `pt-mcp --stdio` | Discover the 64 enterprise tools. Plan and validate a two-router network with one Server-PT. Confirm that invalid intent and an absent deployment are refused before transport. |
| `pt-mcp-mail` | Discover three tools. Plan the five measured profiles and the two larger offline cases. Check that an oversized request and unapproved run and status calls are refused. |

The enterprise service tool `pt_apply_enterprise_services` accepts
`intent_json`, `deployment_id`, `packet_tracer_version` and `run_label`.
A real application needs the corresponding deployment and transport. The
installer test also compiles the named DNS, HTTP and HTTPS fixture and
checks the catalog for build `9.0.1.0858` and an unmeasured build.
An email setup record alone cannot establish delivery.

For an offline example call `pt_plan_mail_exchange` with
`{"pcs": 3}` and expect six messages. With `{"pcs": 9, "representative": true}`
expect 18. Exhaustive plans use one message per directed pair. The 200
and 1,000 PC plans count 39,800 and 999,000 respectively. Only planning
was checked at these sizes.

## What the Packet Tracer records establish

These observations belong to their source revisions. Installing a wheel
or passing CI does not repeat them.

| Service | Recorded scope and limits |
| --- | --- |
| [SP-1 routed DNS and HTTP](evidence/sp1-routed-01/README.md#episodes) | Default catalog on `a04369a` with two HQ clients and six clients across one to three routers. Readiness follow-up on `849e497`. |
| [SP-2 native DHCP and HTTP](server-pt-dhcp-public-delivery.md#decisive-live-evidence) | Episode 11 on `dda07fc0` verified two native rows and two cold HTTP reads through the registered handler. [E29 and E30](../../engineering/change-briefs/server-pt-sp2-capacity-successor.md#e29-and-e30-both-profiles-passed-after-the-review) on `66ad78bf` verified 93 and 437 service checks for 11 and 54 clients over the file channel. Scope is limited to the recorded service checks. |
| [SP-3 public mail](evidence/public-mail/README.md) | Five completed jobs on `5737cd6d` verified 76 messages on recipient PCs, including DHCP on three PCs and all 30 directed pairs across two VLANs. Nine PCs at three sites and the 20-PC LAN used representative traffic. Stopped jobs remain separate. |
| [SP-4 web and DNS](../../engineering/change-briefs/server-pt-sp4-verification.md#results-by-scenario) | Fixed PC clients read the expected content by address and name over the file channel, including inter-VLAN and branch cases. DNS returned nine expected answers and five explicit missing names. Disabled-listener rejection in WEB-04 and WEB-05 remains inconclusive. |

For a new mail job follow the [public workflow](public-mail.md) in the
qualified WSL and Windows checkouts. It needs a fresh approved identity,
matching clean source trees, a checkout-local editable environment on each
side, the authenticated HTTP bridge and the native Windows desktop helpers.
The product controls Qt retrieval and verifies the PC receipt after the
window closes. Keep the original failure and recovery records. Never retry
an uncertain send or receive. The wheel grants no authority to run a lab.
No authentication, encryption or certificate property is qualified here.

## Before distribution

1. Compare the source identity and digest, then verify the same artifact on
   both systems. Keep the checkout, interpreter versions and command results
   with the review record.
2. Check the [delivery suite and CI](../../testing.md) on the candidate.
   Hosted runners build their own wheels. Record any limits separately.
3. Obtain the owner's release decision before tagging or publishing.

If a check fails, keep its error and discard only the disposable environment.
To restore an installed version, verify the previous wheel against its own
source and recorded digest and install it in a fresh environment. Preserve
the operator profile, campaign records and spent job IDs.
