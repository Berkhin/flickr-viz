"""Dependency wiring for the route layer.

Services are constructed per request from the singletons the lifespan owns.
They are stateless wrappers around those singletons, so this costs an object
allocation and buys constructor injection — no module-level globals outside the
lifespan context (CLAUDE.md §4.1).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from app.core.config import Settings, get_settings
from app.core.lifespan import RESOURCES_ATTRIBUTE, AppResources
from app.services.dataset_service import DatasetService
from app.services.search_service import SearchService


def get_resources(request: Request) -> AppResources:
    """Pull the startup-created resource bundle off the application state.

    Args:
        request: The in-flight request, used only to reach ``app.state``.

    Returns:
        The resources created by the lifespan.

    Raises:
        RuntimeError: If the lifespan never ran. This is a programming error —
            typically an app constructed without its ``lifespan`` — not a
            client fault, so it is deliberately not a 4xx.
    """
    resources = getattr(request.app.state, RESOURCES_ATTRIBUTE, None)
    if not isinstance(resources, AppResources):
        raise RuntimeError(
            "Application resources are unavailable; the lifespan did not run. "
            "Construct the app via app.main.create_app()."
        )
    return resources


ResourcesDep = Annotated[AppResources, Depends(get_resources)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def get_dataset_service(resources: ResourcesDep) -> DatasetService:
    """Build the dataset service for this request."""
    return DatasetService(resources.image_repository)


def get_search_service(resources: ResourcesDep) -> SearchService:
    """Build the search service for this request."""
    return SearchService(
        repository=resources.image_repository,
        model=resources.clip_model,
        device=resources.settings.torch_device,
    )


DatasetServiceDep = Annotated[DatasetService, Depends(get_dataset_service)]
SearchServiceDep = Annotated[SearchService, Depends(get_search_service)]
