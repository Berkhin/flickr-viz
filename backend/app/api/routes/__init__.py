"""HTTP route modules, aggregated into a single API router."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.routes import dataset, search

api_router = APIRouter()
api_router.include_router(dataset.router)
api_router.include_router(search.router)

__all__ = ["api_router"]
