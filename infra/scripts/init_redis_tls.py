"""Create a private CA and Redis server certificate once, on the backend host."""

import argparse
import ipaddress
import os
import subprocess
from pathlib import Path


def initialize(directory, server_ip):
    address = str(ipaddress.ip_address(server_ip))
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(directory, 0o700)
    if any(directory.iterdir()):
        raise FileExistsError(
            "TLS directory must be empty; existing keys are preserved"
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
        "-x509",
        "-newkey",
        "rsa:3072",
        "-nodes",
        "-sha256",
        "-days",
        "365",
        "-keyout",
        "ca.key",
        "-out",
        "ca.crt",
        "-subj",
        "/CN=fridge-redis-ca",
        "-addext",
        "basicConstraints=critical,CA:TRUE",
        "-addext",
        "keyUsage=critical,keyCertSign,cRLSign",
    )
    openssl(
        "req",
        "-new",
        "-newkey",
        "rsa:3072",
        "-nodes",
        "-keyout",
        "redis.key",
        "-out",
        "redis.csr",
        "-subj",
        "/CN=redis",
    )
    (directory / "server.ext").write_text(
        "basicConstraints=critical,CA:FALSE\n"
        "keyUsage=critical,digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=serverAuth\n"
        "subjectKeyIdentifier=hash\n"
        "authorityKeyIdentifier=keyid,issuer\n"
        f"subjectAltName=DNS:redis,IP:127.0.0.1,IP:{address}\n"
    )
    openssl(
        "x509",
        "-req",
        "-in",
        "redis.csr",
        "-CA",
        "ca.crt",
        "-CAkey",
        "ca.key",
        "-CAcreateserial",
        "-out",
        "redis.crt",
        "-days",
        "90",
        "-sha256",
        "-extfile",
        "server.ext",
    )
    for path in directory.iterdir():
        os.chmod(path, 0o600 if path.name == "ca.key" else 0o644)
    # redis.key must be readable by the container UID, protected on the host by
    # directory 0700. Never mount or copy ca.key to a client.
    openssl("verify", "-CAfile", "ca.crt", "redis.crt")
    print("Created CA and Redis certificate (90 days). No private key was printed.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--server-ip", required=True)
    args = parser.parse_args()
    initialize(args.directory.resolve(), args.server_ip)


if __name__ == "__main__":
    main()
