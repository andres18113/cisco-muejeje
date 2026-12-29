"""One private child-pipe rendezvous for a read-only IPC sample."""

import json
import queue
import secrets
import subprocess
import threading
import time

SCRIPT = """
var state='unknown';
try {
 var dm=ipc.appWindow().getDialogManager();
 var a=dm.getDialog('SP3A');
 var b=dm.getDialog('SP3B');
 if(!a && !b) state='absent';
 else if(!a && b && b.hasDesktop()===true) {
   state=String(dm.getFocusedDialogName())==='SP3B'?'recipient':'unfocused';
 } else state='other';
} catch(ignored) {}
reportResult(JSON.stringify({nonce:nonce,state:state}));
"""


def read(exchange, label):
    """Correlate a single non-secret dialog reading."""
    nonce = secrets.token_hex(16)
    reply = exchange(label, "var nonce=" + json.dumps(nonce) + ";" + SCRIPT)
    if (
        type(reply) is dict
        and set(reply) == {"nonce", "state"}
        and reply["nonce"] == nonce
        and reply["state"] in ("absent", "recipient", "unfocused", "other")
    ):
        return reply["state"]
    return "unknown"


def handshake(receive, sample, send, expired):
    """Permit one IPC request and one bounded reply."""
    raw = receive()
    state = "unrequested"
    if raw == b"observe":
        if expired():
            raise TimeoutError()
        state = sample()
        if expired():
            raise TimeoutError()
        send(state)
        raw = receive()
    if not raw or raw == b"observe" or receive() or expired():
        raise ValueError("worker protocol")
    return raw, state


def run(command, exchange, cancelled, deadline):
    """Supervise one UI worker with a private reply pipe."""
    stop = min(deadline, time.monotonic() + 35)

    def expired():
        return cancelled() or time.monotonic() >= stop

    if expired():
        raise TimeoutError()
    lines = queue.Queue()
    child = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )

    def drain():
        for _ in range(3):
            raw = child.stdout.readline(2049)
            lines.put(raw.rstrip(b"\r\n"))
            if not raw:
                break

    def receive():
        while not expired():
            try:
                return lines.get(timeout=0.1)
            except queue.Empty:
                continue
        raise TimeoutError()

    def send(state):
        child.stdin.write(state.encode("ascii") + b"\n")
        child.stdin.flush()

    thread = threading.Thread(target=drain, daemon=True)
    try:
        thread.start()
        raw, state = handshake(receive, lambda: read(exchange, "after"), send, expired)
        if child.wait(timeout=max(0, stop - time.monotonic())) or expired():
            raise RuntimeError("worker")
        return raw, state
    finally:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=3)
        child.stdin.close()
        thread.join(timeout=1)
        if thread.is_alive():
            raise RuntimeError("reader held")
        child.stdout.close()
