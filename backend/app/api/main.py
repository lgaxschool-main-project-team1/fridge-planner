"""FastAPI application: middleware, routers and error handlers."""

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import auth as auth_api
from app.api import dinner_plans as dinner_plans_api
from app.api import job_responses as job_responses_api
from app.api import jobs as jobs_api
from app.api.errors import (
    request_validation_error_handler,
    routing_error_handler,
    unexpected_error_handler,
)
from app.api.households import consents as household_consents_api
from app.api.households import household as households_api
from app.api.households import images as household_images_api
from app.api.households import invitation_acceptance as invitation_acceptance_api
from app.api.households import invitations as household_invitations_api
from app.api.households import profiles as household_profiles_api
from app.api.request_context import RequestIDMiddleware

app = FastAPI(title="Fridge Planner API")
app.add_middleware(RequestIDMiddleware)
app.include_router(auth_api.router)
app.include_router(households_api.router)
app.include_router(household_consents_api.router)
app.include_router(household_profiles_api.router)
app.include_router(household_invitations_api.router)
app.include_router(invitation_acceptance_api.router)
app.include_router(household_images_api.router)
app.include_router(jobs_api.router)
app.include_router(dinner_plans_api.router)
app.include_router(job_responses_api.router)
app.add_exception_handler(auth_api.AuthUnavailable, auth_api.auth_unavailable_handler)
app.add_exception_handler(RequestValidationError, request_validation_error_handler)
app.add_exception_handler(StarletteHTTPException, routing_error_handler)
app.add_exception_handler(Exception, unexpected_error_handler)


@app.get("/health")
def health() -> dict[str, str]:
    """Report API process liveness."""
    return {"status": "ok"}
