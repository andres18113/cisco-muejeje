// Read-only IOS control, Cisco help commandReference/2800_advip_15.1.html.
// A changed table is context only. It cannot explain a lost ICMP echo.
function cmTrafficArpState(text, target, port) {
    var lines = text.trim().split(/\r?\n/), own = false, seen = {}, state = "ABSENT";
    if (lines.length < 2 || lines.length > 513 ||
        !/^Protocol Address Age \(min\) Hardware Addr Type Interface$/.test(lines[0].replace(/\s+/g," ")))
        return "UNREADABLE";
    for (var i = 1; i < lines.length; ++i) {
        var cells = lines[i].trim().split(/\s+/), ip = cmRadioIp(cells[1]), mac = cmRadioMac(cells[3]);
        if (cells.length !== 6 || cells[0] !== "Internet" || !ip || seen[ip] ||
            !/^(?:-|\d{1,6})$/.test(cells[2]) || !mac || /^0+$/.test(mac) ||
            (parseInt(mac.slice(0,2),16) & 1) || cells[4] !== "ARPA" ||
            !/^[A-Za-z]+\d+(?:[/.]\d+)*$/.test(cells[5])) return "UNREADABLE";
        seen[ip] = true;
        if (ip === target.action.gateway) own = cells[2] === "-" && cells[5] === port;
        if (ip === target.ip || mac === target.mac) {
            state = state === "ABSENT" && ip === target.ip && mac === target.mac &&
                cells[5] === port && cells[2] !== "-" ? "MATCH" : "CONFLICT";
        }
    }
    return own ? state : "UNREADABLE";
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
    var state = cmTrafficArpState(table, to, port);
    read(to);
    guard();
    cmClosedRecord(a, "traffic-arp-" + slot, {label:label, state:state, at_ms:at, verified:false});
}
