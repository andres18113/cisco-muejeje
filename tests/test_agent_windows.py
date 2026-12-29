"""Exercise cross-process publication and real Windows sharing semantics."""

import subprocess
import sys

import pytest
from test_agent_protocol import BUILD, QUERY, SESSION, make_session

from packet_tracer_mcp.infrastructure.agent import AgentError, MailboxAgent

_PEER = """
import json
from pathlib import Path
import sys
import time

folder = Path(sys.argv[1])
deadline = time.monotonic()+8
for seq in (1,2):
    while True:
        if time.monotonic()>deadline:
            raise RuntimeError('Request timed out')
        batch=list((folder/'in').glob('*.json'))
        if batch:
            try:
                packet=batch[0].read_text()
            except FileNotFoundError:
                continue
            req=json.loads(packet)
            if req['seq']==seq:
                break
        time.sleep(0.003)
    identity=json.loads((folder/'engine.json').read_text(encoding='utf-8-sig'))
    identity["last_seq"]=seq
    reply={key:req[key] for key in ('v','session','seq','op','name')}
    reply.update(build=identity['build'],request=packet,outcome='COMPLETED',
                 started=seq!=1, code='OK',value=identity if seq==1 else {'devices':[],'links':[]},
                 end=req['op'])
    output=json.dumps(reply)
    with (folder/'out'/batch[0].name).open('w', encoding='utf-8') as stream:
        stream.write(output[:20])
        stream.flush()
        time.sleep(.075)
        stream.write(output[20:])
"""


def test_partial_receipts_across_processes(tmp_path):
    """A paused peer writing incomplete receipts never causes a second send."""
    folder = make_session(tmp_path)
    client = MailboxAgent(BUILD, tmp_path, timeout=4)
    with subprocess.Popen(
        [sys.executable, "-B", "-c", _PEER, str(folder)]
    ) as responder:
        result = client.dispatch(QUERY)
        assert responder.wait(timeout=10) == 0
    assert result.outcome == "COMPLETED"
    assert result.value == {"devices": [], "links": []}
    assert result.key.seq == 2
    assert len(list((folder / "out").glob("*.json"))) == 2


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="Windows denies unlink while an input handle remains open",
)
def test_held_input_handle_defers_retirement(tmp_path):
    """Release a Windows sharing violation and settle the same operation."""
    folder = make_session(tmp_path)
    client = MailboxAgent(BUILD, tmp_path, timeout=0.8)
    script = (
        _PEER.replace(
            "output=json.dumps(reply)",
            "if seq==2: held=batch[0].open('rb')\n    output=json.dumps(reply)",
        )
        + "\ntime.sleep(1)\nheld.close()"
    )
    with subprocess.Popen(
        [sys.executable, "-B", "-c", script, str(folder)]
    ) as responder:
        result = client.dispatch(QUERY)
        assert result.outcome == "UNKNOWN" and result.code == "CLEANUP_PENDING"
        with pytest.raises(AgentError):
            client.dispatch(QUERY)
        assert responder.wait(timeout=10) == 0
    assert client.settle(result.key).outcome == "COMPLETED"
    assert result.key.session == SESSION
