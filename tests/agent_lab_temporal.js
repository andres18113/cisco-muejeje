// Deterministic synthetic IPC faults. These exercise observable disagreements
// during a call, without assuming a particular lookup count or object cache.
"use strict";
const assert = require("node:assert/strict");

const device = name => ({name, model: "PC-PT", type: 8, x: 10, y: 25});
const connect = (a, b) => ({
    device_a: a, port_a: "Eth0", device_b: b, port_b: "Eth1", cable: 8100
});
const first = connect("First", "Middle");
const second = connect("Middle", "Last");

function linkedLab(mock, lifetime) {
    const clock = lifetime(), f = mock(clock.wrap);
    for (const name of ["First", "Middle", "Last"]) f.run("create", device(name));
    f.run("connect", first);
    f.run("connect", second);
    assert.equal(f.run("observe").state, "OWNED");
    clock.next();
    return {f, clock};
}

function inject(f, clock, fault) {
    const middle = f.net.getDevice("Middle");
    const left = middle.getPort("Eth1"), right = middle.getPort("Eth0");
    const link = left.getLink(), other = right.getLink();
    const peer = link.getPort1();
    const alias = obj => ({...obj, getObjectUuid: () => clock.uuid(obj)});
    let triggered = false;
    function during(obj, method, change) {
        const original = obj[method];
        obj[method] = (...args) => {
            obj[method] = original;
            triggered = true;
            change();
            return original(...args);
        };
    }
    const faults = {
        "serial changes during port lookup": () =>
            during(middle, "getPort", () => { middle.serial = "changed"; }),
        "owner replaced during port lookup": () =>
            during(middle, "getPort", () => {
                f.devices[f.devices.indexOf(middle)] = {...middle};
            }),
        "serial changes during link enumeration": () =>
            during(f.net, "getLinkAt", () => { middle.serial = "changed"; }),
        "cable changes during link enumeration": () =>
            during(f.net, "getLinkAt", () => { link.getConnectionType = () => 8101; }),
        "reciprocal link disappears during enumeration": () =>
            during(f.net, "getLinkAt", () => { right.link = null; }),
        "reciprocal link disappears during port lookup": () =>
            during(middle, "getPort", () => { right.link = null; }),
        "duplicate port UUID during enumeration": () =>
            during(f.net, "getLinkAt", () => { right.getObjectUuid = () => clock.uuid(left); }),
        "cable changes during reciprocal lookup": () =>
            during(right, "getLink", () => { other.getConnectionType = () => 8101; }),
        "another port changes owner during link lookup": () =>
            during(link, "getPort1", () => { right.getOwnerDevice = () => peer.getOwnerDevice(); }),
        "stale port view": () => {
            const old = alias(peer);
            link.getPort1 = () => {
                triggered = true;
                peer.getObjectUuid = () => clock.uuid(left);
                return old;
            };
        },
        "stale owner view": () => {
            const owner = peer.getOwnerDevice(), old = alias(owner);
            peer.getOwnerDevice = () => old;
            during(owner, "getPort", () => { owner.getObjectUuid = () => clock.uuid(left); });
        },
        "stale link view": () => {
            const old = alias(link);
            peer.getLink = () => {
                triggered = true;
                link.getObjectUuid = () => clock.uuid(left);
                return old;
            };
            left.getLink = () => old;
        }
    };
    if (fault === "different serial by name" || fault === "missing port by name") {
        // A matching UUID alone cannot resolve conflicting native views.
        const view = alias(middle), lookup = f.net.getDevice;
        if (fault === "different serial by name") view.getSerialNumber = () => "changed";
        else view.getPort = () => null;
        f.net.getDevice = name => {
            if (name !== middle.name) return lookup(name);
            triggered = true;
            return view;
        };
    } else {
        faults[fault]();
    }
    return () => triggered;
}

function testConflictingViews(mock, lifetime) {
    const failures = [];
    for (const fault of [
        "different serial by name", "missing port by name",
        "serial changes during port lookup", "owner replaced during port lookup",
        "serial changes during link enumeration", "cable changes during link enumeration",
        "reciprocal link disappears during enumeration", "reciprocal link disappears during port lookup",
        "duplicate port UUID during enumeration", "cable changes during reciprocal lookup",
        "another port changes owner during link lookup", "stale port view",
        "stale owner view", "stale link view"
    ]) {
        const {f, clock} = linkedLab(mock, lifetime);
        const effects = f.trace.slice();
        const triggered = inject(f, clock, fault);
        const report = f.run("observe");
        assert(triggered(), "fault did not run: " + fault);
        if (report.state !== "REFUSED" || report.code !== "LAB_CHANGED") {
            failures.push(fault);
            continue;
        }
        assert.deepEqual(report.devices, []);
        assert.deepEqual(report.links, []);
        assert.equal(f.run("observe").code, "LAB_QUARANTINED");
        f.refuse("disconnect", first, "LAB_QUARANTINED");
        assert.deepEqual(f.trace, effects);
        assert.equal(clock.stale(), 0);
    }
    assert.deepEqual(failures, [], "missed identity changes on the first observation");
}

// Receipt boundaries are observations, not an atomic history. The final
// topology read alone cannot distinguish a replacement with the same visible
// fields. Never treat cleanup advice as authority to skip a fresh check.
// A transient change that leaves every observed scalar identical, or a
// replacement inside a native remove-by-name, needs simulator support or
// exclusive workspace access. No such atomicity is claimed here.
function recreateAt(f, clock, changed, phase) {
    const original = device("Original"), next = device("Next");
    f.run("create", original);
    clock.next();
    function recreate() {
        const old = f.net.getDevice(original.name);
        const replacement = f.device(old.name, old.x);
        if (changed === "uuid") replacement.serial = old.serial;
        else replacement.getObjectUuid = () => clock.uuid(old);
        f.devices[f.devices.indexOf(old)] = replacement;
    }
    const topology = () => f.ops["topology.observe"].run({});
    if (phase === "before") {
        recreate();
        assert.equal(f.run("observe").code, "LAB_CHANGED");
        return;
    }

    assert.equal(f.run("observe").state, "OWNED");
    if (phase === "preflight") recreate();
    topology();
    if (phase === "guard") {
        f.app.getVersion = () => { recreate(); return "9.0.1.0858"; };
    }
    if (phase === "preflight" || phase === "guard") {
        f.refuse("create", next, "LAB_CHANGED");
        return;
    }
    if (phase === "effect") {
        const add = f.logical.addDevice;
        f.logical.addDevice = (...args) => {
            const name = add(...args);
            recreate();
            return name;
        };
        // The write has started. It must never be classified as a safe refusal.
        assert.throws(() => f.run("create", next),
            error => f.op("create").refusalCode(error) === null);
        assert.equal(f.trace.filter(event => event === "add").length, 2);
        return;
    }

    assert(f.run("create", next).created);
    if (phase === "post") {
        recreate();
        assert.equal(f.run("observe").code, "LAB_CHANGED");
        return;
    }
    assert.equal(f.run("observe").state, "OWNED");
    recreate();
    topology();
    f.refuse("delete", {name: original.name}, "LAB_CHANGED");
}

function testRecreation(mock, lifetime) {
    for (const changed of ["uuid", "serial"]) {
        for (const phase of ["before", "preflight", "guard", "effect", "post", "final"]) {
            const clock = lifetime(), f = mock(clock.wrap);
            recreateAt(f, clock, changed, phase);
            f.refuse("delete", {name: "Original"}, "LAB_QUARANTINED");
            assert(!f.trace.includes("remove"), changed + " at " + phase);
            assert.equal(clock.stale(), 0);
        }
    }
}

module.exports = function testTemporalIdentity(mock, lifetime) {
    testConflictingViews(mock, lifetime);
    testRecreation(mock, lifetime);
};
