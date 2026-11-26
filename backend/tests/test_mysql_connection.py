import pytest

from app.mysql_connection import mysql_settings


@pytest.fixture
def files(tmp_path):
    password = tmp_path / "password"
    password.write_text("s3cret\n")
    ca = tmp_path / "ca.crt"
    ca.write_text("placeholder; unit tests do not connect")
    return password, ca


def env(password, **extra):
    return {
        "ONEEAT_MYSQL_USER": "fridge_runtime",
        "ONEEAT_MYSQL_DATABASE": "fridge_planner",
        "ONEEAT_MYSQL_PASSWORD_FILE": str(password),
        **extra,
    }


def test_loopback_without_ca_is_plain_local_connection(files):
    password, _ = files
    settings = mysql_settings(env(password))
    assert settings["host"] == "127.0.0.1" and settings["port"] == 3306
    assert settings["password"] == "s3cret"
    assert settings["autocommit"] is True
    assert "ssl_ca" not in settings


def test_remote_host_uses_verified_tls(files):
    password, ca = files
    settings = mysql_settings(
        env(password, ONEEAT_MYSQL_HOST="10.20.2.6", ONEEAT_MYSQL_CA_FILE=str(ca))
    )
    assert settings["host"] == "10.20.2.6"
    assert settings["ssl_ca"] == str(ca)
    assert settings["ssl_verify_cert"] is True
    assert settings["ssl_verify_identity"] is True


def test_remote_host_without_ca_is_refused(files):
    password, _ = files
    with pytest.raises(ValueError, match="CA_FILE is required"):
        mysql_settings(env(password, ONEEAT_MYSQL_HOST="10.20.2.6"))


def test_missing_ca_file_is_refused(files, tmp_path):
    password, _ = files
    with pytest.raises(ValueError, match="CA certificate file is missing"):
        mysql_settings(env(password, ONEEAT_MYSQL_CA_FILE=str(tmp_path / "missing.crt")))


@pytest.mark.parametrize("port", ["0", "65536"])
def test_port_range(files, port):
    password, _ = files
    with pytest.raises(ValueError, match="between 1 and 65535"):
        mysql_settings(env(password, ONEEAT_MYSQL_PORT=port))


def test_empty_password_is_refused(tmp_path):
    password = tmp_path / "password"
    password.write_text("\n")
    with pytest.raises(ValueError, match="empty"):
        mysql_settings(env(password))
