"""Demo-only Worker tools: the default adapters plus mock product label proofs.

Mounted into the Worker by ``compose.worker.demo.yaml`` only. The products are
invented for the #125 demo (Mock), not real label checks. Never point a
production Worker at this module.
"""

import json
from contextlib import closing
from hashlib import sha256
from typing import Any
from uuid import UUID

from app.db.connection import open_mysql
from app.db.households.consents import read_current_consent
from app.jobs.worker_claim import ClaimedJob
from app.planning.allergens import normalize_all
from app.planning.school_meal import LUNCH_ALLERGENS
from app.worker.tools_factory import (
    DinnerPlanTools,
    MealRecordTools,
    MonthlyReportTools,
    SchoolMealTools,
    StockVideoTools,
    _dinner_catalog,
    create_tools_factory,
)

# Mock products for C001's processed ingredients. Allergens follow the assumed
# raw materials: soy sauce and gochujang contain soybean and wheat, and the oil
# is assumed to be canola (soybean oil would need "대두").
MOCK_PRODUCT_ALLERGENS = {
    "soy_sauce": ["대두", "밀"],
    "gochujang": ["대두", "밀"],
    "oil": [],
}


MOCK_LABEL_REVISION = 1


def _demo_substitute() -> dict[str, Any]:
    product_id = "partner-mock-001"
    original = {
        "product_id": product_id,
        "allergy_numbers": [5],
        "flagged_allergens": ["대두"],
        "unknown_components": [],
    }
    label_hash = sha256(json.dumps(original, sort_keys=True).encode()).hexdigest()
    return {
        "product_id": product_id,
        "name": "시연용 두부 채소 도시락",
        "is_partner": True,
        "source": "partner_mock",
        "food_groups": ["채소", "단백질"],
        "product_facts": {**original, "label_hash": label_hash},
    }


class DemoDinnerPlanTools(DinnerPlanTools):
    def _partner_enabled(self, household_id: str) -> bool:
        self._require_household(household_id)
        with open_mysql() as connection, closing(connection.cursor()) as cursor:
            choices = read_current_consent(cursor, household_id).choices
        return choices.service_use and choices.partner_display

    def load_substitute_candidates(self, household_id: str, meal_date: str) -> dict[str, Any]:
        enabled = self._partner_enabled(household_id)
        return {
            "partner_display": enabled,
            "candidates": [_demo_substitute()] if enabled else [],
        }

    def load_product_facts(self, household_id: str, product_id: str) -> dict[str, Any] | None:
        if not self._partner_enabled(household_id):
            return None
        product = _demo_substitute()
        return product if product["product_id"] == product_id else None

    def load_label_context(
        self, household_id: str, ingredient_ids: list[str], *, profile_version: int | None = None
    ) -> dict[str, Any]:
        context = super().load_label_context(
            household_id, ingredient_ids, profile_version=profile_version
        )
        for ingredient_id in ingredient_ids:
            if ingredient_id not in MOCK_PRODUCT_ALLERGENS:
                continue
            product_id = f"mock:{ingredient_id}"
            allergens = list(MOCK_PRODUCT_ALLERGENS[ingredient_id])
            canonical = normalize_all(allergens)
            original = {
                "product_id": product_id,
                "source": "team_mock",
                "allergy_numbers": [
                    number for number, name in LUNCH_ALLERGENS.items() if name in canonical
                ],
                "flagged_allergens": allergens,
                "revision": MOCK_LABEL_REVISION,
            }
            label_hash = sha256(json.dumps(original, sort_keys=True).encode()).hexdigest()
            context["current_product_ids"][ingredient_id] = product_id
            context["product_facts"][ingredient_id] = {**original, "label_hash": label_hash}
            context["label_proofs"][f"mock-proof:{ingredient_id}"] = {
                "ingredient_id": ingredient_id,
                "product_id": product_id,
                "status": "confirmed",
                "allergens": allergens,
                "label_hash": label_hash,
            }
        return context


def _demo_dinner_tools(job: ClaimedJob) -> DemoDinnerPlanTools:
    return DemoDinnerPlanTools(job, _dinner_catalog())


_select_tools = create_tools_factory(
    dinner_plan=_demo_dinner_tools, school_meal=SchoolMealTools, meal_record=MealRecordTools,
    monthly_report=MonthlyReportTools,
    stock_video=StockVideoTools,
)


def tools_for_job(job: ClaimedJob) -> Any:
    """Entry point for ONEEAT_DINNER_TOOLS_FACTORY in the isolated demo."""
    UUID(job.household_id)
    return _select_tools(job)
