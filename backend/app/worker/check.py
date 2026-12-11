"""Private CLI probes; no public HTTP endpoint and no credentials in output."""

import argparse
import os
import socket
import ssl
import sys

from app.worker.config import JOB_TASK, QUEUE, TASK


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


def beta_dinner(app):
    """Check production graph registration, dinner catalog and database access."""
    from app.db.checkpointer import open_mysql_checkpointer
    from app.db.connection import check as check_mysql
    from app.planning.catalog import (
        dinner_reviewed_menus_enabled,
        is_data_reviewed,
        load_dinner_catalog,
        offerable_menus,
    )

    production_factory = "app.worker.tools_factory:tools_for_job"
    factory = os.environ.get("ONEEAT_DINNER_TOOLS_FACTORY")
    task_registered = JOB_TASK in app.tasks
    factory_available = factory == production_factory and task_registered
    print(f"{'PASS' if factory_available else 'FAIL'} production dinner task registration")

    reviewed_pool = dinner_reviewed_menus_enabled()
    offered = [
        menu
        for menu in offerable_menus(load_dinner_catalog(), reviewed=reviewed_pool)
        if (menu.get("menu_class") or {}).get("dinner") is not False
    ]
    reviewed = sum(is_data_reviewed(menu) for menu in offered)
    catalog_ready = len(offered) > 0 and reviewed == len(offered)
    pool = "verified + data-reviewed main" if reviewed_pool else "verified"
    print(
        f"{'PASS' if catalog_ready else 'FAIL'} "
        f"dinner menus ({pool}) with data review: {reviewed}/{len(offered)}"
    )

    check_mysql()
    with open_mysql_checkpointer() as saver:
        saver.get_tuple({"configurable": {"thread_id": "beta-dinner-readiness"}})
    print("PASS MySQL and checkpoint access")

    if not factory_available or not catalog_ready:
        raise RuntimeError("Dinner deployment prerequisites are missing")


def main():
    parser = argparse.ArgumentParser()
    checks = {
        "health": health,
        "smoke": smoke,
        "reject-untrusted": reject_untrusted,
        "beta-dinner": beta_dinner,
    }
    parser.add_argument("mode", choices=checks)
    args = parser.parse_args()
    try:
        from app.worker.celery_app import app

        try:
            checks[args.mode](app)
        finally:
            app.close()
    except Exception as error:
        # Connection exceptions can embed credential-bearing URLs.
        print(f"Worker check failed ({type(error).__name__}).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
