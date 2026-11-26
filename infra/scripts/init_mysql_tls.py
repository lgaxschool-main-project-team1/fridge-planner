"""Issue a MySQL server certificate from the existing private CA, once.

Reuses the CA made by init_redis_tls.py, so clients that already trust
``ca.crt`` (the Agent Worker) need no new trust anchor. MySQL gets its own key.
"""

import argparse
import ipaddress
import os
import subprocess
from pathlib import Path


def initialize(directory, server_ip):
    address = str(ipaddress.ip_address(server_ip))
    for name in ("ca.crt", "ca.key"):
        if not (directory / name).is_file():
            raise FileNotFoundError(f"{name} is missing; run init_redis_tls.py first")
    names = ("mysql.key", "mysql.csr", "mysql.crt", "mysql.ext")
    if any((directory / name).exists() for name in names):
        raise FileExistsError(
            "MySQL certificate files already exist; existing keys are preserved"
        )

    def openssl(*args):
        subprocess.run(
            ["openssl", *args],
            cwd=directory,
            check=True,
            capture_output=True,
            timeout=60,
        )

    openssl(
        "req",
        "-new",
        "-newkey",
        "rsa:3072",
        "-nodes",
        "-keyout",
        "mysql.key",
        "-out",
        "mysql.csr",
        "-subj",
        "/CN=mysql",
    )
    (directory / "mysql.ext").write_text(
        "basicConstraints=critical,CA:FALSE\n"
        "keyUsage=critical,digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=serverAuth\n"
        "subjectKeyIdentifier=hash\n"
        "authorityKeyIdentifier=keyid,issuer\n"
        f"subjectAltName=DNS:mysql,IP:127.0.0.1,IP:{address}\n"
    )
    openssl(
        "x509",
        "-req",
        "-in",
        "mysql.csr",
        "-CA",
        "ca.crt",
        "-CAkey",
        "ca.key",
        "-CAcreateserial",
        "-out",
        "mysql.crt",
        "-days",
        "90",
        "-sha256",
        "-extfile",
        "mysql.ext",
    )
    # mysql.key must be readable by the container UID; the host side is
    # protected by the 0700 directory, as for redis.key.
    for name in names:
        os.chmod(directory / name, 0o644)
    openssl("verify", "-CAfile", "ca.crt", "mysql.crt")
    print("Created MySQL certificate (90 days). No private key was printed.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--server-ip", required=True)
    args = parser.parse_args()
    initialize(args.directory.resolve(), args.server_ip)


if __name__ == "__main__":
    main()
