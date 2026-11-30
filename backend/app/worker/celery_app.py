"""Celery CLI entry point."""

import os

from app.worker.config import create_app

app = create_app()

tools_factory_path = os.environ.get("ONEEAT_DINNER_TOOLS_FACTORY")
if tools_factory_path:
    from celery.utils.imports import symbol_by_name

    from app.worker.tasks import register_job_task

    tools_for_job = symbol_by_name(tools_factory_path)
    if not callable(tools_for_job):
        raise ValueError("ONEEAT_DINNER_TOOLS_FACTORY must name a callable")
    register_job_task(app, tools_for_job=tools_for_job)
