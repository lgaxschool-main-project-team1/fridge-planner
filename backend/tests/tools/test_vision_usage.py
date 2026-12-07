import logging
from unittest.mock import MagicMock

import pytest

from app.tools import vision_response


def test_incomplete_response_counts_provider_usage_without_logging_inputs(monkeypatch, caplog):
    connection = MagicMock()
    response = connection.getresponse.return_value.__enter__.return_value
    response.status = 200
    response.read.return_value = (
        b'{"status":"incomplete","output":[{"private":"provider text"}],'
        b'"usage":{"input_tokens":83,"input_tokens_details":{"cached_tokens":16},"output_tokens":7}}'
    )
    monkeypatch.setattr(vision_response, "HTTPSConnection", lambda *_, **__: connection)

    with caplog.at_level(logging.INFO), pytest.raises(ValueError, match="did not complete"):
        vision_response.response_text(
            {
                "model": "test-model",
                "text": {"format": {"name": "fridge_vision"}},
                "input": ["private image"],
            },
            "private key",
        )

    assert "schema=fridge_vision completed=False" in caplog.text
    assert "input_tokens=83 cached_input_tokens=16 output_tokens=7" in caplog.text
    assert "private image" not in caplog.text
    assert "private key" not in caplog.text
    assert "provider text" not in caplog.text
