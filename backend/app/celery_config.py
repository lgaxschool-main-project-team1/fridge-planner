"""Infrastructure-only Celery factory; importing the API needs no Redis secrets."""

import os
import re
import ssl
from pathlib import Path
from urllib.parse import quote

from celery import Celery

QUEUE = "fridge-infra"
TASK = "infra.ping"


def create_app(environ=None):
    env = os.environ if environ is None else environ
    host = env.get("REDIS_HOST", "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", host):
        raise ValueError("REDIS_HOST must be a hostname or IPv4 address")
    password = (
        Path(env.get("REDIS_PASSWORD_FILE", "/run/secrets/redis_password")).read_text().strip()
    )
    if not password:
        raise ValueError("Redis password file must not be empty")
    ca_file = env.get("REDIS_CA_FILE", "/run/secrets/redis_ca")
    if not Path(ca_file).is_file():
        raise ValueError("Redis CA certificate file is required")
    tls = {"ssl_cert_reqs": ssl.CERT_REQUIRED, "ssl_ca_certs": ca_file, "ssl_check_hostname": True}
    base = f"rediss://:{quote(password, safe='')}@{host}:6379"
    app = Celery("fridge", broker=f"{base}/0", backend=f"{base}/1")
    app.conf.update(
        broker_use_ssl=tls,
        redis_backend_use_ssl=dict(tls),
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        task_default_queue=QUEUE,
        task_routes={TASK: {"queue": QUEUE}},
        task_create_missing_queues=False,
        broker_connection_timeout=5,
        broker_connection_retry_on_startup=True,
        broker_connection_max_retries=5,
        broker_transport_options={"socket_connect_timeout": 5, "socket_timeout": 5},
        result_backend_transport_options={"retry_policy": {"timeout": 5}},
        redis_socket_connect_timeout=5,
        redis_socket_timeout=5,
        task_publish_retry=False,
        worker_prefetch_multiplier=1,
        result_expires=300,
        timezone="Asia/Seoul",
        enable_utc=True,
    )

    @app.task(name=TASK, soft_time_limit=20, time_limit=30)
    def infrastructure_ping():
        return {"status": "ok"}

    return app
