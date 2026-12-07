from unittest.mock import Mock, call

import pytest
from kombu.exceptions import OperationalError

from app.jobs.dispatch import DispatchBatchError, dispatch_stale_jobs


@pytest.mark.parametrize("error", [ValueError("private input"), OperationalError("private broker")])
def test_dispatch_batch_handles_individual_and_connection_failures(error, capsys):
    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.fetchall.return_value = [("first", 1, 0), ("second", 2, 0)]
    cursor.execute.return_value = 1
    publish = Mock(side_effect=[error, None])

    if isinstance(error, OperationalError):
        with pytest.raises(OperationalError):
            dispatch_stale_jobs(connection, publish=publish)
        publish.assert_called_once_with("first")
        connection.commit.assert_called_once()
    else:
        with pytest.raises(DispatchBatchError, match="Published 1 job notification"):
            dispatch_stale_jobs(connection, publish=publish)
        assert publish.call_args_list == [call("first"), call("second")]
        assert connection.commit.call_count == 2
        assert "private input" not in capsys.readouterr().err


def test_dispatch_warns_once_at_threshold_without_suppressing_publication(caplog):
    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.fetchall.return_value = [("threshold", 1, 4), ("past_threshold", 1, 5), ("stale", 1, 4)]
    cursor.execute.side_effect = [3, 1, 1, 0]
    publish = Mock()

    assert dispatch_stale_jobs(connection, publish=publish) == 2
    assert publish.call_args_list == [call("threshold"), call("past_threshold")]
    warnings = [record.getMessage() for record in caplog.records]
    assert warnings == [
        "Job still unclaimed after automatic redispatch job_id=threshold attempts=5"
    ]
