from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.db import checkpointer, connection
from app.planning import catalog
from app.worker.check import beta_dinner, health, smoke
from app.worker.config import JOB_TASK, TASK, create_app


@pytest.fixture
def celery_app(tmp_path):
    secret = tmp_path / "password"
    secret.write_text("p@ss/word")
    ca = tmp_path / "ca.crt"
    ca.write_text("placeholder; unit tests do not connect")
    app = create_app(
        {"REDIS_HOST": "redis", "REDIS_PASSWORD_FILE": str(secret), "REDIS_CA_FILE": str(ca)}
    )
    yield app
    app.close()


def test_json_only_and_escaped_credentials(celery_app):
    assert celery_app.conf.broker_url == "rediss://:p%40ss%2Fword@redis:6379/0"
    assert celery_app.conf.result_backend.endswith("/1")
    assert celery_app.conf.accept_content == ["json"]
    assert celery_app.conf.broker_use_ssl["ssl_check_hostname"] is True
    assert celery_app.conf.redis_backend_use_ssl["ssl_cert_reqs"] == 2
    assert celery_app.conf.task_publish_retry is False
    assert celery_app.tasks[TASK].apply().get() == {"status": "ok"}


def test_empty_secret_rejected(tmp_path):
    secret = tmp_path / "password"
    secret.write_text("\n")
    with pytest.raises(ValueError, match="must not be empty"):
        create_app({"REDIS_HOST": "redis", "REDIS_PASSWORD_FILE": str(secret)})


def test_health_requires_own_worker_response(monkeypatch):
    monkeypatch.setattr("app.worker.check.socket.gethostname", lambda: "this-worker")
    app = Mock()
    app.control.inspect.return_value.ping.return_value = {"celery@other": {"ok": "pong"}}
    with pytest.raises(RuntimeError):
        health(app)
    app.control.inspect.assert_called_once_with(destination=["celery@this-worker"], timeout=3)


def test_smoke_rejects_wrong_result_and_cleans_up():
    app = Mock()
    result = app.send_task.return_value
    result.get.return_value = {"status": "wrong"}
    with pytest.raises(RuntimeError):
        smoke(app)
    result.forget.assert_called_once()


def test_missing_ca_rejected(tmp_path):
    secret = tmp_path / "password"
    secret.write_text("password")
    with pytest.raises(ValueError, match="CA certificate"):
        create_app(
            {
                "REDIS_HOST": "redis",
                "REDIS_PASSWORD_FILE": str(secret),
                "REDIS_CA_FILE": str(tmp_path / "missing.crt"),
            }
        )


@pytest.mark.parametrize(
    ("factory", "registered", "reviewed", "ready"),
    [
        ("app.worker.tools_factory:tools_for_job", True, [True], True),
        ("app.worker.demo_tools_factory:tools_for_job", True, [True], False),
        ("app.worker.tools_factory:tools_for_job", False, [True], False),
        ("app.worker.tools_factory:tools_for_job", True, [], False),
        ("app.worker.tools_factory:tools_for_job", True, [True, False], False),
    ],
)
def test_beta_dinner_checks_factory_catalog_and_database(
    monkeypatch, factory, registered, reviewed, ready
):
    monkeypatch.setenv("ONEEAT_DINNER_TOOLS_FACTORY", factory)
    app = SimpleNamespace(tasks={JOB_TASK} if registered else set())
    latest = [{"status": "verified", "reviewed": item} for item in reviewed]
    snack = {"status": "verified", "menu_class": {"dinner": False}}
    published = Mock(return_value=latest + [snack])
    monkeypatch.delenv("ONEEAT_DINNER_REVIEWED_MENUS", raising=False)
    monkeypatch.setattr(
        catalog, "load_dinner_catalog", lambda: SimpleNamespace(published=published)
    )
    monkeypatch.setattr(catalog, "is_data_reviewed", lambda menu: menu["reviewed"])
    db = Mock()
    saver = Mock()
    monkeypatch.setattr(connection, "check", db)
    monkeypatch.setattr(checkpointer, "open_mysql_checkpointer", lambda: nullcontext(saver))

    if ready:
        beta_dinner(app)
    else:
        with pytest.raises(RuntimeError, match="prerequisites"):
            beta_dinner(app)

    published.assert_called_once_with(("verified",))
    db.assert_called_once_with()
    saver.get_tuple.assert_called_once()
