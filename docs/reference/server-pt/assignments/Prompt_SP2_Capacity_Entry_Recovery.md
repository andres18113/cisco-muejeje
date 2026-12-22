# SP-2 capacity recovery after E17

Campaign `SERVER-PT-SP2-CAPACITY-RECOVERY-05`. This prospective work
order defines one private attempt to measure the 54-client fixture after
correcting how a registered read treats a dropped console entry. It grants
nothing by itself: the attempt may start only after the operator approves it
and names the exact executing commit.

## Prerequisites

Verify the sealed private E12 mixed archive and the sealed E17 stop before
opening the campaign. E12's manifest SHA-256 is
`f96d7ac0d0a98de79d0f732d4109414a135204d8cf8269f9f66a594c837a80cc`.
E17's manifest SHA-256 is
`1d72b45992ff0524a8ee952bc37a9934b2a3998296fbff922898b524af73611a`.
E17 settled as stopped after 890 operations. It had set 49 clients to DHCP
mode and none held a lease, because the DHCP service was never enabled. Its
workspace was restored, its owned process retired normally, and its exit
census was empty.

E15, E16 and E17 each lost the BR2 relay readback to one dropped console
entry: `enable`, Return, then `show`. The maintained correction accepts an
answer only after the console shows its command. One relay read sends its
registered read-only query at most three times. It repeats the query only when
the command never appeared, when two dispatches overlap, or when a paged answer
was left unfinished. It repeats a pager key only while the transcript is
unchanged. A complete captured answer is final.

Before launch, require the clean published commit and tree, passing local
affected checks, and the checkout-local runtime with a newly observed empty
lab. Hosted CI is not a precondition.

## Scope and resources

Use one episode, one attempt and the maintained
`SP2-CAPACITY-PRODUCT@2` fixture, with 36 HQ, 13 BR1 and 5 BR2 wired
PC-PT clients on one Server-PT. Build `9.0.1.0858` and the fixed
`file` channel are required. Keep all selected devices, links, ports,
profile, source, process, receiver and ownership checks. A lost or
unobservable prerequisite, failed persistence, exhausted budget or unknown
effect stops the attempt. Preserve its evidence, then perform proven
owned cleanup. The maintained graceful retirement may discard the save
prompt for this exact owned disposable document.

| Allocation | Operations | Seconds |
| --- | ---: | ---: |
| Capacity qualification including its protected stage reservation | 6,000 | 10,800 |
| Local lifecycle before and after qualification, 600 seconds per side | 0 | 1,200 |
| Protected campaign cleanup | 1,000 | 600 |
| Campaign ceiling | 7,000 | 12,600 |

Keep the underlying stage reserve of 131 operations and 5,400 seconds.
Enforce the original conservation rules for used, refused and unsettled
resources. This campaign has a new identity and prospective allowance.
It does not release or reuse the allocation of E13, E14, E15, E16 or E17. Force
termination, replay of uncertain effects and activation of default grants
are out of scope.

## Success

Require a single native run with 54 uniquely attributed and stable leases,
correct IP, mask, gateway, DNS, one authority per segment, precise pool
policy and relay with forward and return routes. Require all selected
clients to pass HTTP by IP, DNS and HTTP by name. Record both product and
terminal observations, exact candidate identity, the completed settlement,
owned restoration and verified graceful exit with an empty final census.
Any narrower result is retained with its exact limitation. Reserved public
acceptance through the registered handler uses its own identity and
evidence.
