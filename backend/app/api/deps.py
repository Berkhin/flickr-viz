"""Dependency wiring for the route layer.

Services are constructed per request from the singletons the lifespan owns.
They are stateless wrappers around those singletons, so this costs an object
allocation and buys constructor injection — no module-level globals outside the
lifespan context (CLAUDE.md §4.1).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Annotated

from fastapi import Depends, Query, Request

from app.core.config import Settings, get_settings
from app.core.lifespan import RESOURCES_ATTRIBUTE, AppResources
from app.models.domain import ImageFilter, QualityFlag
from app.models.schemas import CaptionNeedle, SplitName
from app.repositories.analysis_repository import AnalysisRepository
from app.services.dataset_service import DatasetService
from app.services.export_service import ExportService
from app.services.projection_service import ProjectionService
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


def resolve_quality_flag(
    image_filter: ImageFilter, analysis: AnalysisRepository | None
) -> ImageFilter:
    """Turn a data-quality flag into the id set it stands for.

    The flag is the one filter dimension that is not a property of a stored
    row — it comes from an offline artefact — so it cannot be compiled into a
    predicate directly. Resolving it here, once, at the edge, means every layer
    below sees an ordinary id restriction and the flag composes with the split
    and caption filters, with pagination, and with export for free.

    A flag requested when no analysis exists resolves to the **empty** set, not
    to "no restriction": the filter is unsatisfiable, and reporting no matches
    is honest where silently ignoring it would not be.

    Args:
        image_filter: Filter as parsed from the request.
        analysis: The loaded analysis, if any.

    Returns:
        An equivalent filter with ``quality_flag`` folded into ``ids``.
    """
    if image_filter.quality_flag is None:
        return image_filter
    selected = frozenset[str]() if analysis is None else analysis.ids_for(image_filter.quality_flag)
    # Sorted so the same request always produces the same predicate string.
    return replace(image_filter, quality_flag=None, ids=tuple(sorted(selected)))


def get_filter_resolver(resources: ResourcesDep) -> Callable[[ImageFilter], ImageFilter]:
    """Provide flag resolution to routes whose filter arrives in a body.

    ``GET`` routes get an already-resolved filter from :func:`get_image_filter`.
    ``POST`` routes build theirs from the payload, so they need the resolution
    step as something they can apply — one call, not logic in the route.
    """
    return lambda image_filter: resolve_quality_flag(image_filter, resources.analysis_repository)


def get_image_filter(
    resources: ResourcesDep,
    split: Annotated[
        list[SplitName] | None,
        Query(description="Repeatable. Restrict to these splits; omit for all."),
    ] = None,
    caption_contains: Annotated[
        CaptionNeedle | None,
        Query(description="Case-insensitive substring that a caption must contain."),
    ] = None,
    quality_flag: Annotated[
        QualityFlag | None,
        Query(description="Restrict to a finding from the offline data-quality pass."),
    ] = None,
) -> ImageFilter:
    """Assemble the shared corpus filter from query parameters.

    A dependency function rather than a Pydantic model annotated with
    ``Query()``: verified on the installed FastAPI 0.141.1 that a query-params
    *model* stops binding as soon as the route declares any sibling query
    parameter — it degrades into a required scalar named after the argument, so
    ``/dataset?split=train&limit=5`` would 422. Plain parameters compose, and a
    ``list[...]`` parameter still collects a repeated key.

    Returning the domain type directly keeps the translation out of every route
    that filters.

    Args:
        resources: Startup singletons, for the analysis the flag resolves against.
        split: Repeated ``split`` query parameters, if any.
        caption_contains: Substring to require in at least one caption.
        quality_flag: Data-quality finding to narrow to.

    Returns:
        The filter to hand to a service, with any quality flag already resolved
        to ids; empty when no parameter is given.
    """
    return resolve_quality_flag(
        ImageFilter(
            splits=tuple(split or ()),
            caption_contains=caption_contains,
            quality_flag=quality_flag,
        ),
        resources.analysis_repository,
    )


ResourcesDep = Annotated[AppResources, Depends(get_resources)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
ImageFilterDep = Annotated[ImageFilter, Depends(get_image_filter)]
FilterResolverDep = Annotated[Callable[[ImageFilter], ImageFilter], Depends(get_filter_resolver)]


def get_dataset_service(resources: ResourcesDep) -> DatasetService:
    """Build the dataset service for this request."""
    return DatasetService(resources.image_repository, resources.analysis_repository)


def get_search_service(resources: ResourcesDep) -> SearchService:
    """Build the search service for this request."""
    return SearchService(
        repository=resources.image_repository,
        model=resources.clip_model,
        device=resources.settings.torch_device,
    )


def get_export_service(resources: ResourcesDep) -> ExportService:
    """Build the export service for this request.

    Composed from the search service rather than the encoder directly, so a
    ranked export ranks by exactly the same code path as the search endpoint.
    """
    return ExportService(
        repository=resources.image_repository,
        search_service=get_search_service(resources),
        projection=resources.projection_repository,
        analysis=resources.analysis_repository,
    )


def get_projection_service(resources: ResourcesDep) -> ProjectionService:
    """Build the projection service for this request.

    Constructed even when no projection was loaded: the service reports the
    absence as a domain error the route can turn into a 404, which keeps the
    "not computed" case out of the dependency layer.
    """
    return ProjectionService(
        repository=resources.image_repository,
        projection=resources.projection_repository,
    )


DatasetServiceDep = Annotated[DatasetService, Depends(get_dataset_service)]
SearchServiceDep = Annotated[SearchService, Depends(get_search_service)]
ExportServiceDep = Annotated[ExportService, Depends(get_export_service)]
ProjectionServiceDep = Annotated[ProjectionService, Depends(get_projection_service)]
