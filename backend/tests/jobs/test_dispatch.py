from unittest.mock import Mock, call

import pytest
from kombu.exceptions import OperationalError

from app.jobs.dispatch import DispatchBatchError, dispatch_stale_jobs


@pytest.mark.parametrize("error", [ValueError("private input"), OperationalError("private broker")])
def test_dispatch_batch_handles_individual_and_connection_failures(error, capsys):
    connection = Mock()
    cursor = connection.cursor.return_value
    cursor.fetchall.return_value = [("first", 1), ("second", 2)]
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
