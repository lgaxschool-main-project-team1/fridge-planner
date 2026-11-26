"""Runtime account SQL: DML-only grants, TLS required, password validated."""

import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "init_mysql_runtime_user",
    Path(__file__).resolve().parents[1] / "scripts" / "init_mysql_runtime_user.py",
)
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)


class RuntimeUserTests(unittest.TestCase):
    def test_dml_only_and_tls_required(self):
        sql = runtime.statements("a" * 64)
        self.assertIn("REQUIRE SSL", sql)
        self.assertIn("REVOKE ALL PRIVILEGES, GRANT OPTION", sql)
        self.assertIn(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON fridge_planner.* TO 'fridge_runtime'@'%'",
            sql,
        )
        for ddl in ("CREATE TABLE", "ALTER TABLE", "DROP", "ALL PRIVILEGES ON"):
            self.assertNotIn(ddl, sql)

    def test_unexpected_password_shape_is_refused(self):
        for bad in ("", "a" * 63, "x" * 64, "a" * 60 + "'; --"):
            with self.assertRaises(ValueError):
                runtime.statements(bad)


if __name__ == "__main__":
    unittest.main()
