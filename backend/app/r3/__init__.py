"""R3 planning/validation tools (계획·검증·Tool).

These are plain functions with no LLM calls. The dinner-plan graph (R2) calls them
through ``DinnerPlanTools``; the server (R6) can call ``validate_plan`` again at
approval time with the same inputs.
"""

from app.r3.dinner_tools import R3DinnerTools

__all__ = ["R3DinnerTools"]
