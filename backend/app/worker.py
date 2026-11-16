"""Celery CLI entry point. Business tasks belong to the R2 integration step."""

from app.celery_config import create_app

app = create_app()
