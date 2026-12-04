import datetime as dt
import socket
import ssl
import threading

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from lolqpop.https import ensure_ca, ensure_server_cert, local_addresses


def handshake(cert: str, key: str, ca: str, server_name: str) -> None:
    """Real TLS connection on 127.0.0.1, the client trusts only the LoLQPop CA."""
    server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ctx.load_cert_chain(cert, key)
    listener = socket.create_server(("127.0.0.1", 0))
    port = listener.getsockname()[1]

    def serve():
        conn, _ = listener.accept()
        try:
            with server_ctx.wrap_socket(conn, server_side=True) as tls:
                tls.recv(1)
        except (ssl.SSLError, OSError):
            pass

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    client_ctx = ssl.create_default_context(cafile=ca)
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
            with client_ctx.wrap_socket(raw, server_hostname=server_name) as tls:
                tls.sendall(b"x")
    finally:
        listener.close()
        thread.join(5)


def test_server_cert_is_trusted_through_the_ca(tmp_path):
    files = ensure_server_cert(tmp_path, ["127.0.0.1", "192.168.1.20"])
    handshake(str(files.cert), str(files.key), str(files.ca_cert), "127.0.0.1")
    cert = x509.load_pem_x509_certificate(files.cert.read_bytes())
    # iOS limit for certificates of own CAs
    assert cert.not_valid_after_utc - cert.not_valid_before_utc < dt.timedelta(days=825)
    ips = {str(i) for i in cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress)}
    assert ips == {"127.0.0.1", "192.168.1.20"}


def test_server_cert_renewed_only_when_needed(tmp_path):
    first = ensure_server_cert(tmp_path, ["127.0.0.1"]).cert.read_bytes()
    assert ensure_server_cert(tmp_path, ["127.0.0.1"]).cert.read_bytes() == first
    ca_before = (tmp_path / "ca.pem").read_bytes()
    # new LAN address: new server certificate, same CA (the phone keeps trusting it)
    assert ensure_server_cert(tmp_path, ["127.0.0.1", "10.0.0.5"]).cert.read_bytes() != first
    assert (tmp_path / "ca.pem").read_bytes() == ca_before


def test_ca_cannot_vouch_for_real_websites(tmp_path):
    """Name constraints: even with the CA key, a certificate for a public name is rejected."""
    ca_cert, ca_key = ensure_ca(tmp_path)
    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.timezone.utc)
    evil = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "example.com")]))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=1))
        .not_valid_after(now + dt.timedelta(days=30))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("example.com"), x509.IPAddress(__import__("ipaddress").ip_address("127.0.0.1"))]), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    cert_path, key_path = tmp_path / "evil.pem", tmp_path / "evil.key"
    cert_path.write_bytes(evil.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    with pytest.raises(ssl.SSLCertVerificationError):
        handshake(str(cert_path), str(key_path), str(tmp_path / "ca.pem"), "127.0.0.1")


def test_local_addresses_only_private():
    addresses = local_addresses(["192.168.0.10", "8.8.8.8", "not-an-ip", "192.168.0.10"])
    assert "127.0.0.1" in addresses and "192.168.0.10" in addresses
    assert "8.8.8.8" not in addresses and addresses.count("192.168.0.10") == 1
