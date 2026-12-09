"""ASGI entry point: `uvicorn desk.main:app`."""

from desk.api import create_app

app = create_app()
