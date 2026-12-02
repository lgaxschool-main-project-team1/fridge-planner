"""Demo-only Worker tools: the default adapters plus mock product label proofs.

Mounted into the Worker by ``compose.worker.demo.yaml`` only. The products are
invented for the #125 demo (Mock), not real label checks. Never point a
production Worker at this module.
"""

from typing import Any
from uuid import UUID

from app.jobs.worker_claim import ClaimedJob
from app.worker.tools_factory import (
    DinnerPlanTools,
    MealRecordTools,
    SchoolMealTools,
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


class DemoDinnerPlanTools(DinnerPlanTools):
    def load_label_context(self, household_id: str, ingredient_ids: list[str]) -> dict[str, Any]:
        context = super().load_label_context(household_id, ingredient_ids)
        for ingredient_id in ingredient_ids:
            if ingredient_id not in MOCK_PRODUCT_ALLERGENS:
                continue
            product_id = f"mock:{ingredient_id}"
            context["current_product_ids"][ingredient_id] = product_id
            context["label_proofs"][f"mock-proof:{ingredient_id}"] = {
                "ingredient_id": ingredient_id,
                "product_id": product_id,
                "status": "confirmed",
                "allergens": list(MOCK_PRODUCT_ALLERGENS[ingredient_id]),
            }
        return context


def _demo_dinner_tools(job: ClaimedJob) -> DemoDinnerPlanTools:
    return DemoDinnerPlanTools(job, _dinner_catalog())


_select_tools = create_tools_factory(
    dinner_plan=_demo_dinner_tools, school_meal=SchoolMealTools, meal_record=MealRecordTools
)


def tools_for_job(job: ClaimedJob) -> Any:
    """Entry point for ONEEAT_DINNER_TOOLS_FACTORY in the isolated demo."""
    UUID(job.household_id)
    return _select_tools(job)
