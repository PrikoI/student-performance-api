"""Create a self-signed LAN certificate for a specific laptop IP address."""

import argparse
import ipaddress
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

ROOT = Path(__file__).resolve().parent


def create_certificate(address, directory=ROOT):
    ip = ipaddress.ip_address(address)
    if ip.version != 4 or not (ip.is_private or ip.is_loopback) or ip.is_unspecified:
        raise ValueError("Use the laptop's private IPv4 address")
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.now(timezone.utc)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Perfecta local node")])
    certificate = (x509.CertificateBuilder()
                   .subject_name(subject).issuer_name(subject)
                   .public_key(private_key.public_key())
                   .serial_number(x509.random_serial_number())
                   .not_valid_before(now - timedelta(minutes=5))
                   .not_valid_after(now + timedelta(days=365))
                   .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip)]), critical=False)
                   .sign(private_key, hashes.SHA256()))
    key_path = Path(directory) / "server.key"
    cert_path = Path(directory) / "server.crt"
    with key_path.open("xb") as output:
        output.write(private_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    with cert_path.open("xb") as output:
        output.write(certificate.public_bytes(serialization.Encoding.PEM))
    return cert_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("lan_ip")
    args = parser.parse_args()
    print(create_certificate(args.lan_ip))
