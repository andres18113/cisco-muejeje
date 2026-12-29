"""Short-lived loopback-only HTTPS endpoint, with a client-pinned certificate."""

import ipaddress
import socket
import ssl
import tempfile
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Thread

import httpx
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


def _tls(storage: Path, port: int, app):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "127.0.0.1")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(minutes=30))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    pem = cert.public_bytes(serialization.Encoding.PEM)
    trust = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    trust.load_verify_locations(cadata=pem.decode("ascii"))
    # The server consumes the key before leaving this private directory.
    with tempfile.TemporaryDirectory(dir=storage) as directory:
        public = Path(directory) / "cert.pem"
        private = Path(directory) / "server.pem"
        public.write_bytes(pem)
        private.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            log_config=None,
            access_log=False,
            ssl_keyfile=str(private),
            ssl_certfile=str(public),
            timeout_graceful_shutdown=8,
        )
        config.load()
    return uvicorn.Server(config), trust


@contextmanager
def endpoint(storage: Path, host, port: int):
    """Listen only on the approved local address and drain before returning."""
    server, trust = _tls(storage, port, host.streamable_http_app())
    with socket.socket() as sock:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(("127.0.0.1", port))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            end = time.monotonic() + 12
            while not server.started and time.monotonic() < end and thread.is_alive():
                time.sleep(0.05)
            if not server.started:
                raise OSError("Local HTTPS host unavailable")
            yield trust
        finally:
            server.should_exit = True
            thread.join(15)
            if thread.is_alive():
                raise OSError("HTTPS service did not drain")


async def invoke(resource: str, trust: ssl.SSLContext, token: str, task):
    """Run one operator action over the official SDK without HTTP retries."""
    async with httpx.AsyncClient(
        verify=trust,
        trust_env=False,
        headers={"Authorization": "Bearer " + token},
        timeout=180,
    ) as client:
        async with streamable_http_client(resource, http_client=client) as (
            read,
            write,
            _,
        ):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await task(session)
