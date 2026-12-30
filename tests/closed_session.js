"use strict";
const {fixture} = require("./closed_fixture.js");
const assert = require("node:assert/strict");
{
    const f = fixture();
    f.step();
    assert.equal(f.host.writes.length, 0);
    const result = f.run();
    assert.equal(result.attempts, 17);
    assert.equal(result.verified, false);
    assert.equal(f.host.writes.length, 16);
    assert.deepEqual(f.saves, [f.base + "/result.pkt"]);
}
{
    const f = fixture();
    f.files.set(f.base + "/copy.pkt", "project");
    assert.equal(f.run({role:"reopen"}).attempts, 1);
    assert.equal(f.opens(), 1);
    assert.equal(f.host.writes.length + f.saves.length, 0);
}
for (const change of [{role:"control"}, {session:"other"}, {issued:1}, {issued:12345001},
    {trial:null}, {target:"arbitrary"}, {build:"wrong"}]) {
    const f = fixture();
    assert.ok(f.run(change).code);
    assert.equal(f.host.writes.length + f.saves.length + f.opens(), 0);
}
for (const block of [
    f => f.setName("saved.pkt"), f => { f.doc.isActivityFile = () => true; },
    f => f.dirs.add(f.base + "/deploy.claim"), f => { f.net.getDeviceCount = () => 1; },
    f => f.files.set(f.path("cancel"), ""), f => f.files.set(f.base + "/result.pkt", "old"),
    f => { f.net.getLinkCount = () => 1; }, f => f.files.delete(f.path("watch-1234.txt"))
]) {
    const f = fixture();
    block(f);
    assert.ok(f.run().code);
    assert.equal(f.host.writes.length + f.saves.length, 0);
}
{
    const f = fixture();
    f.app.fileSaveAsAsync = path => { f.saves.push(path); throw Error("after dispatch"); };
    assert.ok(f.run().code);
    assert.equal(f.saves.length, 1);
}
{
    const f = fixture(), add = f.ws.addDevice;
    f.ws.addDevice = (...args) => {
        if (f.host.writes.length) throw Error("uncertain");
        return add(...args);
    };
    assert.ok(f.run().code);
    assert.equal(f.host.writes.length, 1);
    assert.deepEqual(f.saves, [f.base + "/partial.pkt"]);
}
{
    const f = fixture(), add = f.ws.addDevice;
    f.ws.addDevice = (...args) => {
        f.files.set(f.path("cancel"), "");
        return add(...args);
    };
    assert.equal(f.run().code, "SUPERVISION_LOST");
    assert.equal(f.host.writes.length, 1);
    assert.equal(f.saves.length, 0);
}

{
    const f = fixture(), add = f.ws.addDevice;
    f.ws.addDevice = (...args) => {
        f.setName("unrelated.pkt");
        return add(...args);
    };
    assert.ok(f.run().code);
    assert.equal(f.files.has(f.path("after-failure.json")), false);
    assert.equal(f.saves.length, 0);
}

for (const limit of [1, 5]) {
    const f = fixture(), io = f.ipc.systemFileManager();
    let drops = 0;
    f.ipc.systemFileManager = () => io;
    const write = io.writePlainTextToFile;
    f.a.files.writePlainTextToFile = (path, text) => {
        if (path.endsWith("/engine.json") && ++drops <= limit) return false;
        return write(path, text);
    };
    const result = f.run();
    if (limit === 1) assert.equal(result.attempts, 17);
    else assert.equal(result.code, "ENGINE_UNAVAILABLE");
}

{
    const f = fixture(), add = f.ws.addDevice;
    f.ws.addDevice = (...args) => {
        if (args[1] === "Motion Detector") {
            assert.equal(args[0], 39);
            return "";
        }
        return add(...args);
    };
    assert.equal(f.run().code, "ADD_EMPTY_UNCHANGED");
    const prior = JSON.parse(f.files.get(f.path("creation-evidence.json")));
    assert.equal(prior.input_type, 39);
    assert.equal(prior.observed_type, null);
    assert.equal(prior.before, prior.after);
    assert.equal(f.host.writes.length, 2);
    assert.deepEqual(f.saves, [f.base + "/partial.pkt"]);
}
