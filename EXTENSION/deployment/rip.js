// Closed CP-SCALE triangle, one remote transit /30 per router. Recognize
// complete rows only. A route in the RIB is not packet forwarding evidence.
function cmClosedRip(name, rows, requireFact) {
    var target = {
        Router4: {remote:8, peers:[2, 6], sites:[18, 17]},
        Router0: {remote:4, peers:[1, 9], sites:[16, 17]},
        Router3: {remote:0, peers:[10, 5], sites:[18, 16]}
    }[name];
    function check(ok) { requireFact(ok, "RIP_TABLE"); }
    check(target && rows.length <= 32);
    var network = "10.0.0." + target.remote;
    var paths = {}, block = "", pending = false, current = "", headers = {};
    rows.forEach(function (line) {
        var header = /^(10\.0\.0\.0\/30|172\.1[678]\.0\.0\/24) is subnetted, 3 subnets$/.exec(line);
        if (header) {
            block = header[1];
            check(!pending && !headers[block]);
            headers[block] = true;
            current = "";
            pending = true;
            return;
        }
        var row = /^(?:R\s+(10\.0\.0\.[048]|172\.1[678]\.[123]0\.0)(\/30|\/24)?\s+)?\[120\/1\] via 10\.0\.0\.(1|2|5|6|9|10), 00:0[0-2]:[0-5][0-9], Serial1\/([01])$/.exec(line);
        check(row);
        if (row[1]) {
            current = row[1];
            var transit = current === network;
            var prefix = transit ? "/30" : "/24";
            var group = transit ? "10.0.0.0/30" : "172." + current.split(".")[1] + ".0.0/24";
            check((transit || current.indexOf("172.") === 0) && !paths[current]);
            check(row[2] ? row[2] === prefix && (!pending || block === group) : block === group);
            if (row[2] && block !== group) block = "";
            pending = false;
            paths[current] = [];
        }
        // A continuation must belong to the immediately preceding R row.
        var index = +row[4];
        check(current && target.peers[index] === +row[3] &&
            (current === network || target.sites[index] === +current.split(".")[1]) &&
            !paths[current][index]);
        paths[current][index] = {next_hop:"10.0.0." + row[3], port:"Serial1/" + index,
            distance:120, metric:1};
    });
    check(!pending && paths[network]);
    return {code:"RIP_ROUTE", scope:"RIP_LEARNED_TRANSIT", verified:false,
        forwardingVerified:false, network:network, prefix:30, paths:paths[network].filter(Boolean)};
}
