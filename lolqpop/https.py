"""HTTPS for the phone app: an own certificate authority (CA) and a server certificate.

Browsers only allow push notifications on secure (HTTPS) pages. LoLQPop creates
its own CA once; the phone installs and trusts its certificate a single time.
The CA is limited by name constraints to local addresses (private IP ranges,
.local names), so even with its key nobody could fake certificates for real
websites. Its private key never leaves this PC.

The server certificate is signed by the CA, covers the PC's current addresses
and is renewed automatically when an address changes or it is about to expire.
"""

from __future__ import annotations

import datetime as dt
import ipaddress
import logging
import secrets
import socket
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

log = logging.getLogger(__name__)

CA_CERT = "ca.pem"
CA_KEY = "ca.key"
SERVER_CERT = "server.pem"
SERVER_KEY = "server.key"
CA_YEARS = 10
# iOS accepts at most 825 days for certificates of own CAs; stay well below
SERVER_DAYS = 397
RENEW_BEFORE_DAYS = 30
# Only these addresses can ever get a certificate from the LoLQPop CA
PERMITTED_NETWORKS = [
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "100.64.0.0/10",  # Tailscale / carrier-grade NAT
    "127.0.0.0/8",
    "169.254.0.0/16",
]
PERMITTED_DNS = ["localhost", "local"]  # "local" also covers *.local (mDNS names)


@dataclass
class TlsFiles:
    cert: Path
    key: Path
    ca_cert: Path


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _write_key(path: Path, key: ec.EllipticCurvePrivateKey) -> None:
    path.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )


def _load_key(path: Path) -> ec.EllipticCurvePrivateKey:
    key = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey):
        raise ValueError("unexpected key type")
    return key


def ensure_ca(folder: Path) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
    """Load the CA, or create it on first use."""
    cert_path, key_path = folder / CA_CERT, folder / CA_KEY
    if cert_path.exists() and key_path.exists():
        try:
            return x509.load_pem_x509_certificate(cert_path.read_bytes()), _load_key(key_path)
        except ValueError:
            log.warning("CA files are broken, creating a new CA (the phone has to trust it again)")
    folder.mkdir(parents=True, exist_ok=True)
    key = ec.generate_private_key(ec.SECP256R1())
    # random suffix: two PCs never get CAs with the same name
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"LoLQPop CA {secrets.token_hex(3)}")])
    now = _now()
    constraints = x509.NameConstraints(
        permitted_subtrees=[x509.IPAddress(ipaddress.ip_network(n)) for n in PERMITTED_NETWORKS]
        + [x509.DNSName(d) for d in PERMITTED_DNS],
        excluded_subtrees=None,
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=365 * CA_YEARS))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True, key_cert_sign=True, crl_sign=True, content_commitment=False,
                key_encipherment=False, data_encipherment=False, key_agreement=False, encipher_only=False, decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(constraints, critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    _write_key(key_path, key)
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    log.info("Created a new LoLQPop CA")
    return cert, key


def local_addresses(extra: list[str] | None = None) -> list[str]:
    """IPv4 addresses of this PC (LAN, VPN, loopback) that the CA may certify."""
    found: list[str] = ["127.0.0.1"]
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(str(info[4][0]))
    except OSError:
        pass
    found += extra or []
    permitted = [ipaddress.ip_network(n) for n in PERMITTED_NETWORKS]
    result: list[str] = []
    for addr in found:
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            continue
        if any(ip in net for net in permitted) and addr not in result:
            result.append(addr)
    return result


def _cert_ips(cert: x509.Certificate) -> set[str]:
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return set()
    return {str(ip) for ip in san.get_values_for_type(x509.IPAddress)}


def ensure_server_cert(folder: Path, addresses: list[str]) -> TlsFiles:
    """Server certificate for these addresses, renewed when needed."""
    ca_cert, ca_key = ensure_ca(folder)
    cert_path, key_path = folder / SERVER_CERT, folder / SERVER_KEY
    files = TlsFiles(cert_path, key_path, folder / CA_CERT)
    if cert_path.exists() and key_path.exists():
        try:
            cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
            fresh = cert.not_valid_after_utc - _now() > dt.timedelta(days=RENEW_BEFORE_DAYS)
            same_ca = cert.issuer == ca_cert.subject
            if fresh and same_ca and set(addresses) <= _cert_ips(cert):
                return files
        except ValueError:
            pass
    key = ec.generate_private_key(ec.SECP256R1())
    now = _now()
    names: list[x509.GeneralName] = [x509.DNSName("localhost")]
    names += [x509.IPAddress(ipaddress.ip_address(a)) for a in addresses]
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "LoLQPop")]))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=SERVER_DAYS))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True, key_cert_sign=False, crl_sign=False, content_commitment=False,
                key_encipherment=False, data_encipherment=False, key_agreement=True, encipher_only=False, decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False
        )
        .sign(ca_key, hashes.SHA256())
    )
    _write_key(key_path, key)
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    log.info("Created a server certificate for %d addresses", len(addresses))
    return files

