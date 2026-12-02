import pytest

from app.api.main import app


@pytest.mark.parametrize(
    ("path", "method", "success_status", "model", "errors"),
    [
        (
            "/v1/households/{hid}/jobs/{job_id}",
            "get",
            "200",
            "JobSnapshot",
            ("401", "404", "422", "503"),
        ),
        (
            "/v1/households/{hid}/jobs/{job_id}/responses",
            "post",
            "202",
            "JobSnapshot",
            ("401", "403", "404", "409", "422", "503"),
        ),
        (
            "/v1/households/{hid}/dinner-plans",
            "post",
            "202",
            "DinnerPlanAccepted",
            ("401", "404", "409", "422", "503"),
        ),
    ],
)
def test_workflow_api_documents_success_and_errors(path, method, success_status, model, errors):
    responses = app.openapi()["paths"][path][method]["responses"]

    assert responses[success_status]["content"]["application/json"]["schema"] == {
        "$ref": f"#/components/schemas/{model}"
    }
    for status in errors:
        assert responses[status]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/ErrorResponse"
        }


def test_snapshot_schema_includes_nullable_graph_data():
    model = app.openapi()["components"]["schemas"]["JobSnapshot"]
    assert set(model["required"]) == {
        "job_id",
        "graph",
        "status",
        "version",
        "pending_input",
        "result_status",
        "result",
    }
    for name in ("pending_input", "result"):
        assert {"type": "null"} in model["properties"][name]["anyOf"]
