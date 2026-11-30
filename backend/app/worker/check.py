"""Private CLI probes; no public HTTP endpoint and no credentials in output."""

import argparse
import socket
import ssl
import sys

from app.worker.config import QUEUE, TASK


def health(app):
    name = f"celery@{socket.gethostname()}"
    replies = app.control.inspect(destination=[name], timeout=3).ping()
    if not replies or replies.get(name) != {"ok": "pong"}:
        raise RuntimeError("Worker did not answer")


def smoke(app):
    result = app.send_task(TASK, queue=QUEUE, expires=30)
    try:
        if result.get(timeout=40, interval=0.5) != {"status": "ok"}:
            raise RuntimeError("Worker result did not match")
    finally:
        result.forget()
    print("Worker queue execution and result retrieval succeeded.")


def reject_untrusted(app):
    from redis import Redis
    from redis.exceptions import ConnectionError

    # Trust system CAs, which must reject our private CA. Do not disable verification.
    client = Redis.from_url(
        app.conf.broker_url,
        ssl_cert_reqs=ssl.CERT_REQUIRED,
        ssl_ca_certs=ssl.get_default_verify_paths().cafile,
        ssl_check_hostname=True,
        socket_connect_timeout=5,
        socket_timeout=5,
    )
    try:
        try:
            client.ping()
        except ConnectionError as error:
            if "CERTIFICATE_VERIFY_FAILED" not in str(error):
                raise RuntimeError("Expected certificate verification failure") from None
        else:
            raise RuntimeError("Untrusted certificate was accepted")
    finally:
        client.close()
    print("Untrusted Redis certificate rejected.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["health", "smoke", "reject-untrusted"])
    args = parser.parse_args()
    try:
        from app.worker.celery_app import app

        try:
            {"health": health, "smoke": smoke, "reject-untrusted": reject_untrusted}[args.mode](app)
        finally:
            app.close()
    except Exception as error:
        # Connection exceptions can embed credential-bearing URLs.
        print(f"Worker check failed ({type(error).__name__}).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
