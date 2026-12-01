import json

from app.db.idempotency import claim_request_key, save_request_result

SCOPE = ("user-1", "household-1", "/v1/households", "11111111-1111-4111-8111-111111111111")


class RecordingCursor:
    def __init__(self, row):
        self.row = row
        self.calls: list[tuple[str, tuple]] = []

    def execute(self, sql, params):
        self.calls.append((" ".join(sql.split()), params))

    def fetchone(self):
        return self.row


def test_claim_reserves_then_locks_the_same_key():
    cursor = RecordingCursor((b"hash", None))

    assert claim_request_key(cursor, SCOPE, b"hash") == (b"hash", None)

    (reserve_sql, reserve_params), (read_sql, read_params) = cursor.calls
    assert reserve_sql.startswith("INSERT INTO idempotency_record")
    assert "ON DUPLICATE KEY UPDATE request_key = request_key" in reserve_sql
    assert reserve_params == (*SCOPE, b"hash")
    assert read_sql.startswith("SELECT request_hash, result FROM idempotency_record")
    assert read_sql.endswith("FOR UPDATE")
    assert read_params == SCOPE


def test_claim_returns_the_stored_hash_and_result_for_a_replay():
    cursor = RecordingCursor((b"first", '{"household_id": "h"}'))

    assert claim_request_key(cursor, SCOPE, b"second") == (b"first", '{"household_id": "h"}')


def test_save_stores_the_result_as_json_for_the_same_scope():
    cursor = RecordingCursor(None)

    save_request_result(cursor, SCOPE, {"image_id": "image-1"})

    ((sql, params),) = cursor.calls
    assert sql.startswith("UPDATE idempotency_record SET result = %s")
    assert json.loads(params[0]) == {"image_id": "image-1"}
    assert params[1:] == SCOPE
