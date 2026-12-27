"use strict";
// Expose only the reads expected from the independently constructed fixture.
const [script, lab] = JSON.parse(require("fs").readFileSync(0, "utf8"));
function observation(fault) {
    const pcs = new Map();
    const users = new Map();
    const message = {
        from: lab.clients[0][2], rcpt: lab.clients[1][2],
        subject: lab.text, content: fault === "stale" ? "old" : lab.text,
    };
    function mailbox() {
        if (fault === "exception") throw Error("private");
        if (fault === "empty") return [];
        if (fault === "extra") return [message, message];
        if (fault === "partial") return [{}];
        return [message];
    }
    lab.clients.forEach(([name, username, mailId, display, server], index) => {
        const user = {
            getUser: () => fault === "user" ? "foreign" : username,
            getMailId: () => mailId, getName: () => display,
            getPop3Server: () => server, getSmtpServer: () => server,
            getMailBox() {
                if (index !== 1) throw Error("sender");
                return {getMails: mailbox};
            }
        };
        const owner = protocol => ({
            getOwnerDevice: () => ({getName: () => fault === protocol ? "foreign" : name})
        });
        const client = {
            getEmailUser: () => user,
            getPop3Client: () => owner("pop"),
            getSmtpClient: () => owner("smtp"),
        };
        users.set(username, {getUser: () => username});
        pcs.set(name, {
            getName: () => name,
            getProcess: key => key === "EmailClient" ? client : null,
        });
    });
    const processes = {
        EmailServer: {getEmailUser: user => users.get(user)},
        SmtpServer: {isEnabled: () => true, getServerDomainName: () => lab.domain},
        Pop3Server: {isEnabled: () => fault !== "disabled"},
    };
    pcs.set(lab.server, {getName: () => lab.server, getProcess: key => processes[key]});
    const ipc = {
        appWindow: () => ({getProcessId: () => fault === "pid" ? 999 : lab.pid}),
        network: () => ({getDevice: name => pcs.get(name)}),
    };
    const reports = [];
    new Function("ipc", "reportResult", script)(ipc, raw => reports.push(raw));
    if (reports.length !== 1) throw Error("reports");
    return reports[0];
}
const results = {};
for (const fault of ["empty", "exact", "extra", "stale", "exception", "partial", "pid", "user", "pop", "smtp", "disabled"]) {
    results[fault] = observation(fault);
}
process.stdout.write(JSON.stringify(results));
