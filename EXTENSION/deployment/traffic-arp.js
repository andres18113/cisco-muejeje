// Read-only IOS control, Cisco help commandReference/2800_advip_15.1.html.
// A changed table is context only. It cannot explain a lost ICMP echo.
function cmTrafficArpState(text, target, port, record) {
    // Keep only the first failed check. Alternate shapes remain unreadable.
    function reject(shape) {
        if (record) record.shape = shape;
        return "UNREADABLE";
    }
    var lines = text.trim().split(/\r?\n/), seen = {}, state = "ABSENT";
    var gateway = "GATEWAY_MISSING";
    if (lines.length < 2) return reject(/\r/.test(lines[0]) ? "CR_ONLY" : "NO_ROWS");
    if (lines.length > 513) return reject("ROW_LIMIT");
    var header = lines[0].replace(/\s+/g," ");
    if (header !== "Protocol Address Age (min) Hardware Addr Type Interface") {
        if (/^(?:[A-Za-z0-9_-]+#)?show arp$/.test(header)) return reject("ECHO");
        if (/^%/.test(header)) return reject("SYSLOG");
        if (/Age\(min\)/.test(header)) return reject("HEADER_AGE");
        if (/Hardware Address/.test(header)) return reject("HEADER_HARDWARE");
        return reject("HEADER");
    }
    for (var i = 1; i < lines.length; ++i) {
        var line = lines[i].trim(), cells = line.split(/\s+/);
        if (/^%/.test(line)) return reject("SYSLOG");
        if (cells.length !== 6) {
            if (!line) return reject("BLANK");
            if (/^[A-Za-z0-9_-]+#$/.test(line)) return reject("PROMPT");
            if (/\bIncomplete\b/i.test(line)) return reject("INCOMPLETE");
            return reject("ROW_WIDTH");
        }
        if (cells[0] !== "Internet") return reject("PROTOCOL");
        var ip = cmRadioIp(cells[1]), mac = cmRadioMac(cells[3]);
        if (!ip) return reject("ADDRESS");
        if (seen[ip]) return reject("DUPLICATE");
        if (!/^(?:-|\d{1,6})$/.test(cells[2])) return reject("AGE");
        if (!mac || /^0+$/.test(mac) || (parseInt(mac.slice(0,2),16) & 1))
            return reject(cells[3] === "Incomplete" ? "INCOMPLETE" : "MAC");
        if (cells[4] !== "ARPA") return reject("TYPE");
        if (!/^[A-Za-z]+\d+(?:[/.]\d+)*$/.test(cells[5])) return reject("INTERFACE");
        seen[ip] = true;
        if (ip === target.action.gateway) {
            if (cells[2] !== "-") gateway = "GATEWAY_AGE";
            else if (cells[5] === port) gateway = null;
            else gateway = cells[5] === port.split(".")[0] ? "GATEWAY_PARENT" : "GATEWAY_PORT";
        }
        if (ip === target.ip || mac === target.mac) {
            state = state === "ABSENT" && ip === target.ip && mac === target.mac &&
                cells[5] === port && cells[2] !== "-" ? "MATCH" : "CONFLICT";
        }
    }
    return gateway ? reject(gateway) : state;
}

function cmTrafficArp(a, r, index, phase, to, guard, read) {
    if (index !== 0 && index !== 2 && index !== 6) return;
    var router = index === 0 ? "Router3" : "Router4";
    var port = "FastEthernet0/0." + (index === 6 ? "30" : "10");
    var slot = index + "-" + phase;
    var label = {router:router, port:port, destination:to.action.id, index:index, phase:phase};
    cmClosedRecord(a, "traffic-arp-intent-" + slot, label);
    guard();
    // The probe already walked full custody. Both reads check physical.owns
    // on fresh wrappers without inserting another 314-device walk here.
    var table = r.reader._arp(router, slot), at = Date.now();
    var record = {label:label, state:null, at_ms:at, verified:false};
    record.state = cmTrafficArpState(table, to, port, record);
    read(to);
    guard();
    cmClosedRecord(a, "traffic-arp-" + slot, record);
}
