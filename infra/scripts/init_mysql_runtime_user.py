"""Create or update the DML-only MySQL runtime account used by the API and Worker.

The account ``fridge_runtime`` may only read and write rows in ``fridge_planner``
and must connect over TLS (``REQUIRE SSL``). Schema changes stay with the
migration account (``fridge_app``). The password is read from a file and sent
to MySQL over stdin; it is never printed or passed on a command line.
"""

import argparse
import re
import subprocess
from pathlib import Path

DATABASE = "fridge_planner"
ACCOUNT = "fridge_runtime"
GRANTS = "SELECT, INSERT, UPDATE, DELETE"
ROOT = 'export MYSQL_PWD="$(cat /run/secrets/mysql_root_password)"; exec mysql --protocol=SOCKET -u root'


def statements(password):
    if not re.fullmatch(r"[a-f0-9]{64}", password):
        raise ValueError("Runtime password must be 64 lowercase hex characters")
    # '%' host: access is limited by the private bind address and ACG, and TLS
    # is enforced per account.
    user = f"'{ACCOUNT}'@'%'"
    return (
        f"CREATE USER IF NOT EXISTS {user} IDENTIFIED BY '{password}' REQUIRE SSL;\n"
        f"ALTER USER {user} IDENTIFIED BY '{password}' REQUIRE SSL;\n"
        f"REVOKE ALL PRIVILEGES, GRANT OPTION FROM {user};\n"
        f"GRANT {GRANTS} ON {DATABASE}.* TO {user};\n"
    )


def apply(container, password_file):
    password = Path(password_file).read_text(encoding="utf-8").strip()
    subprocess.run(
        ["docker", "exec", "-i", container, "sh", "-ec", ROOT],
        input=statements(password).encode(),
        check=True,
        # SQL errors could echo the statement; keep stderr out of logs.
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=60,
    )
    print(
        f"Applied {ACCOUNT} account ({GRANTS}, REQUIRE SSL). Password was not printed."
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--container", required=True, help="running MySQL container ID or name"
    )
    parser.add_argument("--password-file", type=Path, required=True)
    args = parser.parse_args()
    apply(args.container, args.password_file)


if __name__ == "__main__":
    main()
