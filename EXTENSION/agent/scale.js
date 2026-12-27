// A bounded read page. Each item retains the exact single-read semantics.
// Never turn a failed observation into an empty, successful endpoint.
function cmScale(ipc, api, services) {
    var read = services["endpoint.observe"];
    function valid(targets) {
        if (!read || read.mutates !== false || !Array.isArray(targets) ||
            !targets.length || targets.length > 128) return false;
        var seen = {};
        for (var i = 0; i < targets.length; i++) {
            var item = targets[i];
            if (!read.validate(item)) return false;
            var id = JSON.stringify([item.name, item.port]);
            if (Object.prototype.hasOwnProperty.call(seen, id)) return false;
            seen[id] = true;
        }
        return true;
    }
    function observe(args) {
        var results = [];
        for (var i = 0; i < args.targets.length; i++) {
            var item = args.targets[i];
            try { results.push(read.run(item)); }
            catch (unavailable) {
                results.push({name: item.name, port: item.port, error: "UNOBSERVABLE"});
            }
        }
        return {results: results};
    }
    return {"endpoint.batch": api.operation(false, {targets: valid}, observe)};
}
