// Bounded endpoint and service primitives. Service flags describe configuration,
// never DNS resolution, page delivery, SMTP submission or POP3 retrieval.
function cmServices(ipc, api) {
    var check = api.requireFact;
    var operation = api.operation;
    var label = api.label;
    var listeners = {
        dns: "DnsServer", http: "HttpServer", https: "HttpsServer",
        smtp: "SmtpServer", pop3: "Pop3Server"
    };

    function serviceName(value) {
        return typeof value === "string" && Object.prototype.hasOwnProperty.call(listeners, value);
    }
    function writable(value) {
        return value === "dns" || value === "http" || value === "https";
    }
    function dnsName(value) {
        if (!label(value) || !/[A-Za-z]/.test(value)) return false;
        var labels = value.split(".");
        for (var i = 0; i < labels.length; ++i) {
            if (!/^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$/.test(labels[i])) return false;
        }
        return true;
    }
    function unicast(value) {
        if (!api.ipv4(value)) return false;
        var first = Number(value.split(".")[0]);
        return first > 0 && first !== 127 && first < 224;
    }
    function address(value) {
        var text = String(value);
        check(api.ipv4(text), "SERVICE_UNREADABLE");
        return text;
    }
    function subnet(value) {
        var text = String(value);
        check(api.mask(text), "SERVICE_UNREADABLE");
        return text;
    }
    function flag(value) {
        check(typeof value === "boolean", "SERVICE_UNREADABLE");
        return value;
    }
    function ownedProcess(name, process) {
        check(process && typeof process.getOwnerDevice === "function", "SERVICE_UNAVAILABLE");
        var owner = process.getOwnerDevice();
        check(owner && owner.getName() === name, "SERVICE_UNAVAILABLE");
        return process;
    }
    function serverProcess(name, id, mutate) {
        var device = mutate ? api.assertOwned(name) : api.exactDevice(name);
        check(device && device.getName() === name, "DEVICE_MISSING");
        check(device.getModel() === "Server-PT", "SERVER_REQUIRED");
        return ownedProcess(name, device.getProcess(id));
    }

    // Gateway and resolver are host-level facts. IP, mask and mode are port facts.
    function endpoint(args) {
        var device = api.exactDevice(args.name);
        var port = api.portAt(ipc.network(), args.name, args.port);
        var ip = ownedProcess(args.name, device.getProcess("HostIpProcess"));
        var resolver = ownedProcess(args.name, device.getProcess("DnsClient"));
        return {
            name: args.name, port: args.port, address: address(port.getIpAddress()),
            mask: subnet(port.getSubnetMask()), dhcp: flag(port.isDhcpClientOn()),
            gateway: address(ip.getDefaultGateway()), dns: address(resolver.getServerIp())
        };
    }

    function listener(args, mutate) {
        return serverProcess(args.name, listeners[args.service], mutate);
    }
    function enabled(process, service) {
        var getter = service === "https" ? process.isHttpsEnabled : process.isEnabled;
        check(typeof getter === "function", "SERVICE_UNAVAILABLE");
        return flag(service === "https" ? process.isHttpsEnabled() : process.isEnabled());
    }
    function observeService(args) {
        var state = enabled(listener(args), args.service);
        return {name: args.name, service: args.service, enabled: state};
    }
    function enable(args, enter) {
        var process = listener(args, true);
        var changed = !enabled(process, args.service);
        if (changed) {
            var tls = args.service === "https";
            check(typeof (tls ? process.setHttpsEnable : process.setEnable) === "function",
                "SERVICE_UNAVAILABLE");
            enter();
            if (tls) process.setHttpsEnable(true);
            else process.setEnable(true);
            check(enabled(process, args.service), "SERVICE_UNREADABLE");
        }
        return {name: args.name, service: args.service, enabled: true, changed: changed};
    }

    function dnsState(process, args) {
        check(typeof process.getARecordWithAddress === "function", "SERVICE_UNAVAILABLE");
        var record = process.getARecordWithAddress(args.hostname, args.address);
        if (record === null) return false;
        check(record && typeof record.name === "string" &&
            record.name.toLowerCase() === args.hostname.toLowerCase() &&
            address(record.ipAddress) === args.address, "SERVICE_UNREADABLE");
        return true;
    }
    function observeDns(args) {
        var p = serverProcess(args.name, "DnsServer");
        return {name: args.name, hostname: args.hostname, address: args.address, present: dnsState(p, args)};
    }
    function addDns(args, enter) {
        var p = serverProcess(args.name, "DnsServer", true);
        var changed = !dnsState(p, args);
        if (changed) {
            check(typeof p.isDomainNameExisted === "function" &&
                typeof p.addARecordToNameServerDb === "function", "SERVICE_UNAVAILABLE");
            check(!flag(p.isDomainNameExisted(args.hostname)), "DNS_CONFLICT");
            enter();
            check(p.addARecordToNameServerDb(args.hostname, args.address) === true &&
                dnsState(p, args), "SERVICE_UNREADABLE");
        }
        return {name: args.name, hostname: args.hostname, address: args.address,
            present: true, changed: changed};
    }

    // Inventory only. Native serverPool transitions require the governed
    // binding, overlap and process-wide exclusion checks in the service runtime.
    function observePool(args) {
        api.portAt(ipc.network(), args.name, args.port);
        var main = serverProcess(args.name, "DhcpServerMain");
        var p = ownedProcess(args.name, main.getDhcpServerProcessByPortName(args.port));
        var active = flag(p.isEnable());
        var q = p.getPool(args.pool);
        if (q === null) {
            return {name: args.name, port: args.port, pool: args.pool, enabled: active, present: false};
        }
        check(q && q.getDhcpPoolName() === args.pool, "SERVICE_UNREADABLE");
        var users = q.getMaxUsers();
        check(api.integer(0, 2147483647)(users), "SERVICE_UNREADABLE");
        return {name: args.name, port: args.port, pool: args.pool, enabled: active, present: true,
            network: address(q.getNetworkAddress()), mask: subnet(q.getSubnetMask()),
            gateway: address(q.getDefaultRouter()), dns: address(q.getDnsServerIp()),
            start: address(q.getStartIp()), end: address(q.getEndIp()), users: users};
    }

    var record = {name: label, hostname: dnsName, address: unicast};
    return {
        "endpoint.observe": operation(false, {name: label, port: label}, endpoint),
        "service.observe": operation(false, {name: label, service: serviceName}, observeService),
        "service.enable": operation(true, {name: label, service: writable}, enable),
        "dns.observe": operation(false, record, observeDns),
        "dns.add": operation(true, record, addDns),
        "dhcp.pool.observe": operation(false, {name: label, port: label, pool: label}, observePool)
    };
}
