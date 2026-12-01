"""R3 planning/validation tools (계획·검증·Tool).

Plain functions with no LLM calls. Graph A (R2, ``app/graphs/graph_a.py``) calls
``R3MenuTools`` in ``menu_tools.py``; graph B and D use ``meal_records.py`` and
graph C uses ``school_meal.py``. Proposed (not wired yet): the server (R6) runs
``recheck_plan`` again at approval time with the same inputs (planning_tools.md 4절).
"""
