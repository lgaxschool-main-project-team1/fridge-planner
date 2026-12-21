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
        (
            "/v1/households/{hid}/school-meals",
            "get",
            "200",
            "SchoolMealList",
            ("401", "404", "422", "500", "503"),
        ),
        (
            "/v1/households/{hid}/plate-calendar",
            "get",
            "200",
            "PlateCalendar",
            ("401", "404", "422", "500", "503"),
        ),
        (
            "/v1/households/{hid}/weekly-balance",
            "get",
            "200",
            "WeeklyBalance",
            ("401", "404", "422", "500", "503"),
        ),
        (
            "/v1/households/{hid}/school-meals/imports",
            "post",
            "202",
            "SchoolMealImportAccepted",
            ("401", "403", "404", "409", "422", "503"),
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


@pytest.mark.parametrize(
    ("route", "method", "success", "errors"),
    [
        ("/auth/kakao/challenge", "post", "200", (503,)),
        ("/auth/kakao", "post", "200", (401, 503)),
        ("/auth/refresh", "post", "200", (401, 503)),
        ("/auth/logout", "post", "204", (503,)),
        ("/me", "get", "200", (401, 503)),
        ("/households", "post", "201", (401, 409, 503)),
        ("/households/{hid}", "get", "200", (401, 403, 404, 503)),
        ("/households/{hid}/members/{member_id}", "delete", "204", (401, 403, 404, 503)),
        ("/households/{hid}/consents", "get", "200", (401, 404, 503)),
        ("/households/{hid}/consents", "put", "200", (401, 403, 404, 409, 503)),
        ("/households/{hid}/profile", "get", "200", (401, 403, 404, 503)),
        ("/households/{hid}/profile", "patch", "200", (401, 403, 404, 409, 503)),
        ("/households/{hid}/meal-sources", "get", "200", (401, 403, 404, 503)),
        (
            "/households/{hid}/dinner-plans/{plan_id}/meal-check",
            "post",
            "202",
            (401, 403, 404, 409, 500, 503),
        ),
        ("/households/{hid}/menus", "get", "200", (401, 403, 404, 500, 503)),
        ("/households/{hid}/favorite-menus", "get", "200", (401, 404, 500, 503)),
        ("/households/{hid}/favorite-menus", "put", "200", (401, 403, 404, 409, 500, 503)),
        ("/households/{hid}/menus/{menu_id}", "get", "200", (401, 403, 404, 409, 500, 503)),
        (
            "/households/{hid}/menus/{menu_id}/confirmation",
            "put",
            "200",
            (401, 403, 404, 409, 500, 503),
        ),
        ("/households/{hid}/meal-sources/{child_id}", "put", "200", (401, 403, 404, 409, 503)),
        ("/households/{hid}/invitations", "post", "201", (401, 403, 404, 409, 503)),
        ("/invitations/accept", "post", "201", (401, 404, 409, 503)),
        ("/households/{hid}/images", "post", "201", (401, 403, 404, 409, 413, 415, 503)),
        ("/households/{hid}/images/{image_id}", "get", "200", (401, 404, 503)),
        ("/households/{hid}/images/{image_id}", "delete", "200", (401, 403, 404, 409, 503)),
        ("/households/{hid}/images/{image_id}/content", "get", "307", (401, 404, 503)),
        ("/households/{hid}/dinner-plans", "get", "200", (401, 404, 500, 503)),
        ("/households/{hid}/dinner-plans/{plan_id}", "get", "200", (401, 404, 500, 503)),
    ],
)
def test_household_and_auth_openapi_matches_success_and_errors(route, method, success, errors):
    responses = app.openapi()["paths"][f"/v1{route}"][method]["responses"]

    if success in {"204", "307"}:
        assert "content" not in responses[success]
    elif route == "/households/{hid}/favorite-menus" and method == "get":
        assert responses[success]["content"]["application/json"]["schema"]["anyOf"] == [
            {"$ref": "#/components/schemas/FavoriteMenus"},
            {"$ref": "#/components/schemas/FavoriteMenusWithNames"},
        ]
    else:
        assert "$ref" in responses[success]["content"]["application/json"]["schema"]
    for status in (*errors, 422):
        response = responses[str(status)]
        assert response["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/ErrorResponse"
        }
    if 401 in errors:
        assert responses["401"]["description"] == "로그인 필요"
        assert responses["401"]["headers"]["WWW-Authenticate"]["schema"]["enum"] == ["Bearer"]


def test_photo_redirect_documents_location_and_privacy_headers():
    responses = app.openapi()["paths"]["/v1/households/{hid}/images/{image_id}/content"]["get"][
        "responses"
    ]
    headers = responses["307"]["headers"]
    assert headers["Location"]["schema"]["format"] == "uri"
    assert headers["Cache-Control"]["schema"]["enum"] == ["no-store"]
    assert headers["Referrer-Policy"]["schema"]["enum"] == ["no-referrer"]
