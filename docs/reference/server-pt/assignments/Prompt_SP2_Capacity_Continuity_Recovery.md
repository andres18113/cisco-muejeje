# SP-2 capacity recovery after E14

Campaign `SERVER-PT-SP2-CAPACITY-RECOVERY-02`. This prospective work
order permits one private attempt to measure the 54-client fixture after
correcting how long the readiness observations may take. The operator
approved this scope and these limits on 2026-12-21.

## Prerequisites

Verify the sealed private E12 mixed archive and the sealed E14 stop before
opening the campaign. E12's manifest SHA-256 is
`f96d7ac0d0a98de79d0f732d4109414a135204d8cf8269f9f66a594c837a80cc`.
E14's manifest SHA-256 is
`6d387eca0d719ed0cc6d9bf4c34b35177162cf58c1397428b070787867e1c0a1`.
E14 settled as stopped after 763 operations with no DHCP mode action. Its
workspace was restored, its owned process retired normally, and its exit
census was empty.

E14's VLAN 10 continuity round needed longer than its fixed 30-second window
to read four switches. Use the maintained correction, which sizes that
window per switch read when an invocation acquires DHCP leases. Independent
review found the routed observation close to the same limit: E12 settled
three routers at 87.6 of 90 seconds. The same invocations therefore get 60
seconds per router. Late, incomplete and blocked paths still refuse. Before launch, require
independent review of the correction and the launcher, the clean published
commit and tree, passing local affected checks, and the checkout-local
runtime with a newly observed empty lab. Hosted CI can run alongside this
experimental attempt. Record its result separately for delivery.

## Scope and resources

Use one episode, one attempt and the maintained
`SP2-CAPACITY-PRODUCT@2` fixture, with 36 HQ, 13 BR1 and 5 BR2 wired
PC-PT clients on one Server-PT. Build `9.0.1.0858` and the fixed
`file` channel are required. Keep all selected devices, links, ports,
profile, source, process, receiver and ownership checks. A lost or
unobservable prerequisite, failed persistence, exhausted budget or unknown
effect stops further effects; preserve the result and only perform proven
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
It does not release or reuse the allocation of E13 or E14. Force
termination, replay of uncertain effects and activation of default grants are out of scope.

## Success

Require a single native run with 54 uniquely attributed and stable leases,
correct IP, mask, gateway, DNS, one authority per segment, precise pool
policy and relay with forward and return routes. Require all selected
clients to pass HTTP by IP, DNS and HTTP by name. Record both product and
terminal observations, exact candidate identity, the completed settlement,
owned restoration and verified graceful exit. Any narrower result is
retained with its exact limitation. Reserved public acceptance through the
registered handler uses its own identity and evidence.
