"""FastAPI application: middleware, routers and error handlers."""

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import appliances as appliances_api
from app.api import auth as auth_api
from app.api import dinner_plans as dinner_plans_api
from app.api import job_responses as job_responses_api
from app.api import jobs as jobs_api
from app.api import meal_records as meal_records_api
from app.api import menus as menus_api
from app.api import monthly_reports as monthly_reports_api
from app.api import recipe_voice as recipe_voice_api
from app.api import school_meals as school_meals_api
from app.api import schools as schools_api
from app.api import shopping as shopping_api
from app.api import thinq_mock as thinq_mock_api
from app.api.errors import (
    ErrorResponse,
    request_validation_error_handler,
    routing_error_handler,
    unexpected_error_handler,
)
from app.api.households import challenge as challenge_api
from app.api.households import challenge_requests as challenge_requests_api
from app.api.households import consents as household_consents_api
from app.api.households import favorite_menus as favorite_menus_api
from app.api.households import household as households_api
from app.api.households import images as household_images_api
from app.api.households import invitation_acceptance as invitation_acceptance_api
from app.api.households import invitations as household_invitations_api
from app.api.households import meal_source as household_meal_source_api
from app.api.households import profiles as household_profiles_api
from app.api.households import stock as household_stock_api
from app.api.households import stock_packages as household_stock_packages_api
from app.api.request_context import RequestIDMiddleware

app = FastAPI(title="Fridge Planner API")
app.add_middleware(RequestIDMiddleware)
for router in (
    auth_api.router,
    appliances_api.router,
    households_api.router,
    household_consents_api.router,
    challenge_api.router,
    challenge_api.share_router,
    household_profiles_api.router,
    challenge_requests_api.router,
    household_invitations_api.router,
    invitation_acceptance_api.router,
    household_images_api.router,
    household_meal_source_api.router,
    household_stock_api.router,
    household_stock_packages_api.router,
    jobs_api.router,
    dinner_plans_api.router,
    meal_records_api.router,
    menus_api.router,
    recipe_voice_api.router,
    monthly_reports_api.router,
    favorite_menus_api.router,
    school_meals_api.router,
    schools_api.router,
    shopping_api.router,
    thinq_mock_api.router,
    job_responses_api.router,
):
    app.include_router(
        router,
        responses={422: {"model": ErrorResponse, "description": "요청 형식 또는 입력값 검증 실패"}},
    )
app.add_exception_handler(auth_api.AuthUnavailable, auth_api.auth_unavailable_handler)
app.add_exception_handler(RequestValidationError, request_validation_error_handler)
app.add_exception_handler(StarletteHTTPException, routing_error_handler)
app.add_exception_handler(Exception, unexpected_error_handler)


@app.get("/health")
def health() -> dict[str, str]:
    """Report API process liveness."""
    return {"status": "ok"}
