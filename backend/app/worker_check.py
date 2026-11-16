"""Private CLI probes; no public HTTP endpoint and no credentials in output."""

import argparse
import socket
import sys

from app.celery_config import QUEUE, TASK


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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["health", "smoke"])
    args = parser.parse_args()
    try:
        from app.worker import app

        try:
            (health if args.mode == "health" else smoke)(app)
        finally:
            app.close()
    except Exception as error:
        # Connection exceptions can embed credential-bearing URLs.
        print(f"Worker check failed ({type(error).__name__}).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
