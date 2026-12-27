# SP-3C.3–C.4 · Independent mail operations and planned traffic

Risk L, base `a9aee50`. Exercise the public mail SDK and generated service
scripts offline. Use temporary, separately witnessed campaigns and synthetic
credentials. Preserve setup authority, the default catalog and all holds.
Exclude real credentials, PT, Windows, network connections, private retrieval,
operator changes and new public capabilities.

## Specs

1. Exercise one private A1 profile through the official client and the
   provisioned host with default capabilities. Use independent approvals
   for the forward and return messages. Check exact content, direction,
   per-sender credentials, replayed reports and restart through status.
   Refuse operation substitutions and a fresh marker on a spent sender.
   Model an external transfer only in the test double. A nonempty paired
   server baseline must stop the inverse before resolving its secret.
2. Use two pre-existing campaigns with distinct setup records, deployments,
   principals, witnesses and grants. Delay a post-send read, lose its answer
   and run another authorized request independently. Check the pending
   status during handoff, deny another operation in the affected campaign,
   retain its reservation after restart and release only confirmed cleanup.
   Inject cancellation around dispatch. Require no more than one send and
   no credential, bearer or message content in public results or evidence.
3. Join a real service plan, generated JavaScript and complete histories
   for 20 and 200 configured clients. Exercise only selected pairs and
   preserve old and unrelated rows. Challenge missing, duplicate and
   misattributed copies. Measure offline cost independently of PT.

## Tasks

- Specs 1–2. Exercise SDK isolation and recovery. Local patch, pre-commit.
- Spec 3. Verify selective traffic in Node. Local patch, pre-commit.

## Log

The SP-3 mission requests evidence across multiple operations and recovery.
The existing compiler and comparator cover large populations separately.
The runtime multiplicity tests cover small cohorts. Store and service tests
already exercise process races and independent pending domains. Existing SDK
tests cover one request, bearer rechecks and read-only status. These additional
checks join the boundaries without releasing sender keys, inferring POP3
authentication or treating offline effects as native observations.

The base run passed 277 offline cases, including six new SDK cases. The
client uses in-memory ASGI, the actual verifier and receipt ledger, default
capabilities and simulated process and PT observations. A lost reply on
the inverse preserved a verified server copy and unknown dispatch and
delivery. The original status remained stable. While a post-send read
stalled, a duplicate returned only the pending report and a second
campaign finished. Both cancellation points retained custody. No product
defect required correction. Socket-dependent operator cases were outside
this check.

The two new scale runs each configured all clients, dispatched 10 or 100
messages and checked five snapshots. Nine faults per population altered
the first, middle and last destinations. Isolated calls took 1.02 and
12.72 seconds locally. These timings measure the Node double with a
subprocess per command. Native budgets and PT capacity remain separate.

The six SDK controls and affected receipt store and status checks also
passed with both candidate receipt patches applied in sequence, 97 cases
in total. This comparison leaves those additive patches separate.
